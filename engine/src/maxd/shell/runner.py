"""Run shell commands through the spawn helper and the sandbox (task 321).

The adapter half of the shell tools; the policy it applies is pure
(:mod:`maxd.shell.classify`, :mod:`maxd.shell.env_filter`,
:mod:`maxd.shell.sandbox`). The runner, ``OutputWindow`` and the login
environment capture are ported from Dot (github.com/senoldogann/Dot at
f220a1e, ``tools/shell.py``) and adapted to hands.md: every command is
spawned by the C helper MaxAgent points at with
``MAX_SHELL_HELPER_PATH``, which disclaims responsibility, so a child
never inherits MaxAgent's privacy grants; without the helper the shell
is unavailable, with no fallback spawn. The helper starts
``sandbox-exec``, which starts ``/bin/zsh -c``; stdin is /dev/null,
stderr merges into stdout, each command gets a new session, and on
timeout, cancel or kill its whole process tree is killed, ``setsid``
children included; when a detached descendant cannot be verified dead,
the outcome says so (review-424). A synchronous run is capped at 100 s
and leaves no background child behind; longer work is a background job
followed with ``shell_poll`` and stopped with ``shell_kill``. Jobs are
keyed by conversation (review-424-r2), deleting the chat kills them
(r3), maxd shutdown kills every job (``close``), and a job whose shell
exited while a background child still runs in its process group counts
as running until the group is empty (r4). Output keeps the head and the
tail (64 KiB + 192 KiB) with an omitted marker, is masked against the
secrets the environment filter dropped, and is fenced as untrusted data
by the tool layer. ``live()`` is re-checked right before the spawn,
after the gate and the login-environment capture.
"""

import asyncio
import contextlib
import logging
import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from secrets import token_hex

from maxd.shell.env_filter import child_env, mask_secrets, secret_values
from maxd.shell.job import Job as _Job
from maxd.shell.job import ShellOutcome
from maxd.shell.job import pump as _pump
from maxd.shell.job import running as _running
from maxd.shell.output import OutputWindow
from maxd.shell.process_tree import group_alive, kill_group, kill_tree
from maxd.shell.sandbox import SANDBOX_EXEC, sandbox_profile
from maxd.shell.sandbox import ssh_private_keys as ssh_private_keys

logger = logging.getLogger(__name__)


#: The spawn helper's path, set by MaxAgent; missing means unavailable.
SHELL_HELPER_PATH_ENV = "MAX_SHELL_HELPER_PATH"

MAX_SYNC_SECONDS = 100
_DRAIN_GRACE_SECONDS = 0.4
#: Reaping bound: wait() hangs while a descendant holds stdout (r3).
_KILL_WAIT_SECONDS = 2.0
_LOGIN_ENV_TIMEOUT_SECONDS = 10.0
#: Background jobs kept for polling; more running than this refuse.
_MAX_JOBS = 32
_MAX_RUNNING_JOBS = 8


class ShellUnavailableError(RuntimeError):
    """The shell cannot run: no spawn helper, or no login environment."""


class ShellRefusedError(RuntimeError):
    """The run ended before the spawn; the command was not taken."""


class ShellRunner:
    """Spawns commands and owns the background jobs.

    ``helper_path`` is read at call time, so a helper that appears or
    disappears with an app update is honoured without a restart.
    ``login_env`` seeds the captured login environment (tests); ``None``
    captures it once, through the helper and the sandbox, on first use.
    """

    def __init__(
        self,
        helper_path: Callable[[], str | None],
        home: Path,
        data_dir: Path,
        shell_path: str,
        sandbox_exec: str,
        login_env: Mapping[str, str] | None,
    ) -> None:
        self._helper_path = helper_path
        self._home = home
        self._data_dir = data_dir
        self._shell_path = shell_path
        self._sandbox_exec = sandbox_exec
        self._login_env: dict[str, str] | None = dict(login_env) if login_env is not None else None
        self._login_lock = asyncio.Lock()
        self._jobs: dict[str, _Job] = {}

    @classmethod
    def on_this_mac(cls, home: Path, data_dir: Path) -> "ShellRunner":
        return cls(
            helper_path=lambda: os.environ.get(SHELL_HELPER_PATH_ENV) or None,
            home=home,
            data_dir=data_dir,
            shell_path="/bin/zsh",
            sandbox_exec=SANDBOX_EXEC,
            login_env=None,
        )

    def helper(self) -> str:
        """The spawn helper's path, or why the shell is unavailable."""
        path = self._helper_path()
        if not path:
            raise ShellUnavailableError(
                "The shell is unavailable: MaxAgent did not provide the spawn helper "
                f"({SHELL_HELPER_PATH_ENV} is missing or empty)."
            )
        if not Path(path).is_file() or not os.access(path, os.X_OK):
            raise ShellUnavailableError(
                "The shell is unavailable: the spawn helper MaxAgent provided is not executable."
            )
        return path

    async def _profile(self, tainted: bool) -> str:
        keys = await asyncio.to_thread(ssh_private_keys, self._home)
        return sandbox_profile(self._home, self._data_dir, keys, tainted)

    async def _environment(self, helper: str) -> dict[str, str]:
        """The filtered child environment, capturing the login
        environment once through the helper and the sandbox."""
        if self._login_env is None:
            async with self._login_lock:
                if self._login_env is None:
                    self._login_env = await self._capture_login_env(helper)
        return child_env(self._login_env)

    async def _capture_login_env(self, helper: str) -> dict[str, str]:
        profile = await self._profile(tainted=True)
        process = await asyncio.create_subprocess_exec(
            helper,
            "--",
            self._sandbox_exec,
            "-p",
            profile,
            self._shell_path,
            "-lc",
            "env -0",
            cwd=str(self._home),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
        )
        try:
            stdout, _stderr = await asyncio.wait_for(
                process.communicate(), _LOGIN_ENV_TIMEOUT_SECONDS
            )
        except TimeoutError as error:
            await asyncio.to_thread(kill_tree, process.pid)
            await process.wait()
            raise ShellUnavailableError(
                "The shell is unavailable: reading the login environment timed out."
            ) from error
        if process.returncode != 0:
            raise ShellUnavailableError(
                "The shell is unavailable: reading the login environment failed "
                f"(exit {process.returncode})."
            )
        env: dict[str, str] = {}
        for entry in stdout.decode("utf-8", errors="replace").split("\0"):
            name, separator, value = entry.partition("=")
            if separator and name:
                env[name] = value
        return env

    def _masked(self, window: OutputWindow) -> str:
        secrets = secret_values(self._login_env or {})
        return mask_secrets(window.render(), secrets)

    async def _spawn(
        self,
        command: str,
        cwd: Path,
        tainted: bool,
        live: Callable[[], bool],
        owner: str,
    ) -> _Job:
        helper = self.helper()
        profile = await self._profile(tainted)
        env = await self._environment(helper)
        if not live():
            raise ShellRefusedError("This run has ended. The command was not taken.")
        process = await asyncio.create_subprocess_exec(
            helper,
            "--",
            self._sandbox_exec,
            "-p",
            profile,
            self._shell_path,
            "-c",
            command,
            cwd=str(cwd),
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
        if process.stdout is None:  # pragma: no cover - PIPE always sets it
            kill_group(process.pid)
            raise ShellUnavailableError("The shell is unavailable: the command has no output pipe.")
        window = OutputWindow()
        reader = asyncio.create_task(_pump(process.stdout, window))
        return _Job(token_hex(8), process, window, reader, time.monotonic(), owner=owner)

    async def _finish(
        self, job: _Job, timed_out: bool, detached_may_remain: bool = False
    ) -> ShellOutcome:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(job.reader), _DRAIN_GRACE_SECONDS)
        if job.finished_at is None:
            job.finished_at = time.monotonic()
        return ShellOutcome(
            job_id=job.job_id,
            running=False,
            exit_code=None if timed_out else job.process.returncode,
            output=self._masked(job.window),
            seconds=job.finished_at - job.started,
            timed_out=timed_out,
            detached_may_remain=detached_may_remain,
        )

    async def _kill_and_wait(self, job: _Job) -> bool:
        """Kill a job's tree off the event loop and reap it; True when a
        detached descendant may remain (review-424-r2)."""
        may_remain = await asyncio.to_thread(kill_tree, job.process.pid)
        try:
            await asyncio.wait_for(asyncio.shield(job.process.wait()), _KILL_WAIT_SECONDS)
        except TimeoutError:
            return True
        if not may_remain:
            job.group_gone = True
        return may_remain

    async def kill_owner(self, owner: str) -> None:
        """Kill one chat's jobs: deleting it leaves none behind (r3)."""
        jobs = [job for job in self._jobs.values() if job.owner == owner]
        for job in jobs:
            self._jobs.pop(job.job_id, None)
        await self._kill_jobs(jobs)

    async def close(self) -> None:
        """Kill every job: maxd shutdown leaves none behind (r2)."""
        jobs = list(self._jobs.values())
        self._jobs.clear()
        await self._kill_jobs(jobs)

    async def _kill_jobs(self, jobs: list[_Job]) -> None:
        # A shell that exited leaving a background child in its group
        # is killed too, not only a shell still running (review-424-r4).
        running = [job for job in jobs if _running(job)]
        if running:
            results = await asyncio.gather(
                *(self._kill_and_wait(job) for job in running),
                return_exceptions=True,
            )
            for job, result in zip(running, results, strict=True):
                if result is True:
                    logger.warning(
                        "shell_job_detached_may_remain",
                        extra={"job_id": job.job_id},
                    )
        for job in jobs:
            job.reader.cancel()
        await asyncio.gather(*(job.reader for job in jobs), return_exceptions=True)

    async def run(
        self,
        command: str,
        cwd: Path,
        timeout_seconds: int,
        background: bool,
        tainted: bool,
        live: Callable[[], bool],
        owner: str,
    ) -> ShellOutcome:
        """Run one command, synchronously (capped) or as a background job.

        ``owner`` is the calling run's conversation id: a background
        job answers only to that chat's poll and kill, from any later
        run of it (review-424-r2).
        """
        if background and sum(_running(job) for job in self._jobs.values()) >= _MAX_RUNNING_JOBS:
            raise ShellUnavailableError(
                f"Too many background shell jobs are running ({_MAX_RUNNING_JOBS}); "
                "poll or kill one first."
            )
        job = await self._spawn(command, cwd, tainted, live, owner)
        if background:
            self._remember(job)
            return ShellOutcome(
                job_id=job.job_id,
                running=True,
                exit_code=None,
                output=self._masked(job.window),
                seconds=0.0,
                timed_out=False,
            )
        timeout = min(timeout_seconds, MAX_SYNC_SECONDS)
        try:
            try:
                await asyncio.wait_for(job.process.wait(), timeout)
            except TimeoutError:
                await self._kill_and_wait(job)
                # Always reported: a descendant that orphaned itself
                # before the kill snapshot cannot be named or verified
                # dead (review-424).
                return await self._finish(job, timed_out=True, detached_may_remain=True)
            if group_alive(job.process.pid):
                # A synchronous run leaves no untracked job behind: a
                # background child still in the group is killed, and
                # the outcome says a detached descendant may remain
                # (review-424-r4). Long work is background=true.
                await self._kill_and_wait(job)
                return await self._finish(job, timed_out=False, detached_may_remain=True)
            return await self._finish(job, timed_out=False)
        except asyncio.CancelledError:
            # Off the event loop, shielded so the kill and the reap
            # finish even though this run is being cancelled; a
            # descendant that may have survived is reported, not
            # silently left (review-424-r2).
            may_remain = await asyncio.shield(self._kill_and_wait(job))
            if may_remain:
                logger.warning("shell command cancelled: a detached descendant may still run")
            raise
        finally:
            job.reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await job.reader

    def _remember(self, job: _Job) -> None:
        self._jobs[job.job_id] = job
        finished = [known for known in self._jobs.values() if not _running(known)]
        for old in finished[: max(0, len(self._jobs) - _MAX_JOBS)]:
            old.reader.cancel()
            del self._jobs[old.job_id]

    async def poll(self, job_id: str, owner: str) -> ShellOutcome | None:
        """A job's state and output so far; ``None`` for an unknown id
        or a job another chat started (review-424-r2)."""
        job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            return None
        if _running(job):
            # The shell may have exited leaving a background child in
            # its group; the job runs until the group is empty (r4).
            return ShellOutcome(
                job_id=job.job_id,
                running=True,
                exit_code=None,
                output=self._masked(job.window),
                seconds=time.monotonic() - job.started,
                timed_out=False,
            )
        return await self._finish(job, timed_out=False)

    async def kill(self, job_id: str, owner: str) -> ShellOutcome | None:
        """Stop a job's whole process tree; ``None`` for an unknown id
        or a job another chat started (review-424-r2)."""
        job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            return None
        # A background child left in the group after the shell exited
        # is killed with the group, exactly like a running shell;
        # before review-424-r4 this reported the job ended and left
        # the child running.
        was_running = _running(job)
        may_remain = await self._kill_and_wait(job) if was_running else False
        # As on timeout: an orphaned detached descendant cannot be
        # verified dead, so a kill of a running job says so.
        return await self._finish(
            job, timed_out=False, detached_may_remain=was_running or may_remain
        )
