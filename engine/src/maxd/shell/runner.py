"""Run shell commands through the spawn helper and the sandbox (task 321).

Adapter half of the shell tools; policy is pure (classify, env_filter,
sandbox). Ported from Dot (github.com/senoldogann/Dot at f220a1e,
``tools/shell.py``) and adapted to hands.md: spawned by the C helper
``MAX_SHELL_HELPER_PATH`` points at, which disclaims responsibility so
a child never inherits MaxAgent's privacy grants; without the helper
the shell is unavailable, with no fallback spawn. The helper starts
``sandbox-exec`` and ``/bin/zsh -c``; stdin is /dev/null, stderr merges
into stdout, each command gets a new session, and on timeout, cancel
or kill its whole tree is killed, ``setsid`` children included; an
unverified descendant is reported (review-424). A synchronous run is
capped at 100 s and leaves no child behind; longer work is a
background job (``shell_poll``/``shell_kill``), keyed by conversation
(r2), killed on chat delete (r3) and shutdown. A job whose shell
exited while a child runs in its group (r4), or whose reader is still
active because a ``setsid`` descendant holds stdout (r5), counts as
running; kill, chat delete and shutdown check every job and run the
tree kill whenever anything may live. Output keeps head and tail
(64 KiB + 192 KiB), is masked against dropped secrets, and is fenced
as untrusted data. ``live()`` is re-checked right before the spawn.
A ``safe`` command runs under ``zsh -f`` with the system PATH, and on
macOS every kill also sweeps orphans by responsible pid (task 589).
"""

import asyncio
import logging
import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from secrets import token_hex

from maxd.shell.env_filter import child_env, mask_secrets, safe_env, secret_values
from maxd.shell.job import Job as _Job
from maxd.shell.job import ShellOutcome
from maxd.shell.job import needs_kill as _needs_kill
from maxd.shell.job import pump as _pump
from maxd.shell.job import running as _running
from maxd.shell.job import stop_tasks as _stop_tasks
from maxd.shell.job import sweepable as _sweepable
from maxd.shell.job import wait_reaped as _wait_reaped
from maxd.shell.job import watch_group as _watch_group
from maxd.shell.login_env import ShellUnavailableError, capture_login_env
from maxd.shell.output import OutputWindow
from maxd.shell.process_tree import kill_group, kill_tree
from maxd.shell.responsible import find_anchor, sweep_orphans
from maxd.shell.sandbox import SANDBOX_EXEC, sandbox_profile
from maxd.shell.sandbox import ssh_private_keys as ssh_private_keys

logger = logging.getLogger(__name__)


#: The spawn helper's path, set by MaxAgent; missing means unavailable.
SHELL_HELPER_PATH_ENV = "MAX_SHELL_HELPER_PATH"

MAX_SYNC_SECONDS = 100
_DRAIN_GRACE_SECONDS = 0.4
#: Reaping bound: wait() hangs while a descendant holds stdout (r3).
_KILL_WAIT_SECONDS = 2.0
#: Background jobs kept for polling; more running than this refuse.
_MAX_JOBS = 32
_MAX_RUNNING_JOBS = 8


class ShellRefusedError(RuntimeError):
    """The run ended before the spawn; the command was not taken."""


class ShellRunner:
    """Spawns commands and owns the background jobs. ``helper_path`` is
    read at call time; ``login_env`` seeds the captured login
    environment (tests), ``None`` captures it once on first use."""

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
        environment once through the helper and sandbox."""
        if self._login_env is None:
            async with self._login_lock:
                if self._login_env is None:
                    self._login_env = await self._capture_login_env(helper)
        return child_env(self._login_env)

    async def _capture_login_env(self, helper: str) -> dict[str, str]:
        profile = await self._profile(tainted=True)
        return await capture_login_env(
            helper, self._sandbox_exec, profile, self._shell_path, self._home
        )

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
        safe: bool,
    ) -> _Job:
        helper = self.helper()
        profile = await self._profile(tainted)
        env = await self._environment(helper)
        # A safe command reads no startup file and finds programs only
        # in the system folders (task 589).
        flags = ("-f", "-c") if safe else ("-c",)
        if not live():
            raise ShellRefusedError("This run has ended. The command was not taken.")
        process = await asyncio.create_subprocess_exec(
            helper,
            "--",
            self._sandbox_exec,
            "-p",
            profile,
            self._shell_path,
            *flags,
            command,
            cwd=str(cwd),
            env=safe_env(env) if safe else env,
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
        job = _Job(token_hex(8), process, window, reader, time.monotonic(), owner=owner)
        job.watcher = asyncio.create_task(_watch_group(job))
        return job

    async def _finish(
        self, job: _Job, timed_out: bool, detached_may_remain: bool = False
    ) -> ShellOutcome:
        # asyncio.wait: a reader the kill cancelled is done, not
        # an error to re-raise (review-424-r6).
        await asyncio.wait({job.reader}, timeout=_DRAIN_GRACE_SECONDS)
        if job.finished_at is None:
            job.finished_at = time.monotonic()
        # A reader still active after the drain grace: something
        # holds the pipe, a detached descendant may remain, and the
        # job latches it for later polls (review-424-r5).
        detached = detached_may_remain or job.detached_may_remain or not job.reader.done()
        job.detached_may_remain = detached
        return ShellOutcome(
            job_id=job.job_id,
            running=False,
            exit_code=None if timed_out else job.process.returncode,
            output=self._masked(job.window),
            seconds=job.finished_at - job.started,
            timed_out=timed_out,
            detached_may_remain=detached,
        )

    async def _kill_and_wait(self, job: _Job) -> bool:
        """Kill a job's tree off the event loop and reap it; True when
        a detached descendant may remain (review-424-r2)."""
        may_remain = False
        if job.anchor is not None:
            # Orphans whose parent chain and group are gone, found by
            # responsible pid before the tree kill takes the anchor:
            # macOS names a dead anchor nowhere (task 589).
            may_remain = await asyncio.to_thread(sweep_orphans, job.anchor)
        if _needs_kill(job):
            # A reaped leader's pid may be reused: never follow its
            # parentage (review-424-r6).
            reaped = job.process.returncode is not None
            tree_remains = await asyncio.to_thread(kill_tree, job.process.pid, reaped)
            if not await _wait_reaped(job.process, _KILL_WAIT_SECONDS):
                tree_remains = True
            elif not tree_remains:
                job.group_gone = True
            may_remain = may_remain or tree_remains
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
        # Every job checked; finished jobs never signalled (r5).
        reader_active = {job.job_id: not job.reader.done() for job in jobs}
        live = [job for job in jobs if _sweepable(job)]
        results = await asyncio.gather(
            *(self._kill_and_wait(job) for job in live), return_exceptions=True
        )
        may_remain = {job.job_id for job, result in zip(live, results, strict=True) if result}
        for job in jobs:
            # An orphan holding stdout is reported even when nothing
            # could be named to signal (review-424-r6).
            if job.job_id in may_remain or reader_active[job.job_id]:
                logger.warning("shell_job_detached_may_remain", extra={"job_id": job.job_id})
        await _stop_tasks(jobs)

    async def run(
        self,
        command: str,
        cwd: Path,
        timeout_seconds: int,
        background: bool,
        tainted: bool,
        live: Callable[[], bool],
        owner: str,
        safe: bool = False,
    ) -> ShellOutcome:
        """Run one command, synchronously (capped) or as a background
        job answering only to ``owner``'s poll and kill (r2). A ``safe``
        command runs under ``zsh -f`` with the system PATH (task 589)."""
        if background and sum(_running(job) for job in self._jobs.values()) >= _MAX_RUNNING_JOBS:
            raise ShellUnavailableError(
                f"Too many background shell jobs are running ({_MAX_RUNNING_JOBS}); "
                "poll or kill one first."
            )
        job = await self._spawn(command, cwd, tainted, live, owner, safe)
        if background:
            self._remember(job)
            # Read after _remember so a cancel during the read still
            # leaves the job tracked for shell_kill, chat delete and
            # shutdown (review-531-r1). The tree kill works without it.
            job.anchor = await asyncio.to_thread(find_anchor, job.process.pid)
            return ShellOutcome(
                job_id=job.job_id,
                running=True,
                exit_code=None,
                output=self._masked(job.window),
                seconds=0.0,
                timed_out=False,
            )
        completed = False
        try:
            result = await self._run_synchronous(job, min(timeout_seconds, MAX_SYNC_SECONDS))
            completed = True
            return result
        finally:
            try:
                if not completed:
                    may_remain = _sweepable(job) and await asyncio.shield(self._kill_and_wait(job))
                    if may_remain or not job.reader.done():
                        logger.warning(
                            "shell command interrupted: a detached descendant may still run"
                        )
            finally:
                await asyncio.shield(_stop_tasks([job]))

    async def _run_synchronous(self, job: _Job, timeout: int) -> ShellOutcome:
        # Cleanup in run() also covers cancellation or failure during the
        # auxiliary anchor lookup, before this job has an anchor assigned.
        job.anchor = await asyncio.to_thread(find_anchor, job.process.pid)
        if not await _wait_reaped(job.process, timeout):
            # Leader, group and reader all done: nothing to
            # signal (review-424-r5).
            needs_kill = _needs_kill(job)
            if _sweepable(job):
                await self._kill_and_wait(job)
            # An orphaned descendant cannot be verified dead, so
            # a kill with anything to kill says so (review-424).
            return await self._finish(job, timed_out=True, detached_may_remain=needs_kill)
        # Drain grace: the reader finishing proves nothing
        # detached still holds stdout (review-424-r5).
        await asyncio.wait({job.reader}, timeout=_DRAIN_GRACE_SECONDS)
        if _needs_kill(job):
            # A synchronous run leaves no untracked job behind:
            # a child in the group or holding stdout is killed
            # where it can be named, and the outcome says a
            # detached descendant may remain (r4, r5).
            await self._kill_and_wait(job)
            return await self._finish(job, timed_out=False, detached_may_remain=True)
        return await self._finish(job, timed_out=False)

    def _remember(self, job: _Job) -> None:
        self._jobs[job.job_id] = job
        finished = [known for known in self._jobs.values() if not _running(known)]
        for old in finished[: max(0, len(self._jobs) - _MAX_JOBS)]:
            old.reader.cancel()
            if old.watcher is not None:
                old.watcher.cancel()
            del self._jobs[old.job_id]

    async def poll(self, job_id: str, owner: str) -> ShellOutcome | None:
        """A job's state and output; ``None`` for an unknown id or
        another chat's job (review-424-r2)."""
        job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            return None
        if _running(job):
            return ShellOutcome(
                job_id=job.job_id,
                running=True,
                exit_code=None,
                output=self._masked(job.window),
                seconds=time.monotonic() - job.started,
                timed_out=False,
                detached_may_remain=job.detached_may_remain,
            )
        return await self._finish(job, timed_out=False)

    async def kill(self, job_id: str, owner: str) -> ShellOutcome | None:
        """Stop a job's whole process tree; ``None`` for an unknown id
        or another chat's job (review-424-r2)."""
        job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            return None
        # The tree kill runs whenever anything may live (r5): a
        # child left in the group (r4) or holding stdout is killed
        # where it can be named; a finished job is not signalled
        # through a possibly reused pid/pgid.
        was_running = _running(job)
        reader_active = not job.reader.done()
        may_remain = await self._kill_and_wait(job) if _sweepable(job) else False
        # An orphaned descendant cannot be verified dead, so a kill
        # of a live job or an active reader says so.
        detached = was_running or reader_active or may_remain
        outcome = await self._finish(job, timed_out=False, detached_may_remain=detached)
        # A descendant that left the group and holds stdout cannot be
        # named, so the kill stops reading it: the job finishes,
        # reported, and frees its running slot (review-424-r6).
        job.reader.cancel()
        await asyncio.gather(job.reader, return_exceptions=True)
        return outcome
