"""Run shell commands through the spawn helper and the sandbox (task 321).

The adapter half of the shell tools; the policy it applies is pure
(:mod:`maxd.shell.classify`, :mod:`maxd.shell.env_filter`,
:mod:`maxd.shell.sandbox`). The runner, ``OutputWindow`` and the login
environment capture are ported from Dot (github.com/senoldogann/Dot at
f220a1e, ``tools/shell.py``) and adapted to hands.md:

- Every command is spawned by the small C helper MaxAgent points at
  with ``MAX_SHELL_HELPER_PATH``, which disclaims responsibility, so a
  child never inherits MaxAgent's privacy grants. Without the helper
  the shell is unavailable; there is no fallback spawn.
- The helper starts ``sandbox-exec`` with the profile, which starts
  ``/bin/zsh -c``. stdin is /dev/null, stderr merges into stdout, each
  command gets a new session, and on timeout, cancel or kill its whole
  process tree is killed, ``setsid`` children included; when a detached
  descendant cannot be verified dead, the outcome says so (review-424).
- A synchronous run is capped at 100 s. Longer work is a background job
  followed with ``shell_poll`` and stopped with ``shell_kill``; only
  the run that started a job may poll or kill it (review-424).
- Output keeps the head and the tail (64 KiB + 192 KiB) with an omitted
  marker, is masked against the secrets the environment filter dropped,
  and is fenced as untrusted data by the tool layer.
- ``live()`` is re-checked right before the spawn, after the gate and
  the login-environment capture, so a Stop that lands while a card was
  open still refuses the spawn.
"""

import asyncio
import contextlib
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from secrets import token_hex

from maxd.shell.env_filter import child_env, mask_secrets, secret_values
from maxd.shell.output import OutputWindow
from maxd.shell.process_tree import kill_group, kill_tree
from maxd.shell.sandbox import SANDBOX_EXEC, sandbox_profile

#: The one environment variable carrying the spawn helper's path, set by
#: MaxAgent from its own bundle location. Missing or empty means the
#: shell is unavailable, with no fallback (like the vault helper).
SHELL_HELPER_PATH_ENV = "MAX_SHELL_HELPER_PATH"

#: The longest a synchronous run may last, whatever the caller asked.
MAX_SYNC_SECONDS = 100
_DRAIN_GRACE_SECONDS = 0.4
_LOGIN_ENV_TIMEOUT_SECONDS = 10.0
#: Background jobs kept for polling; finished ones beyond this are
#: forgotten oldest first, and more running than this refuse to start.
_MAX_JOBS = 32
_MAX_RUNNING_JOBS = 8
#: Files in ~/.ssh that are not private keys.
_SSH_PUBLIC_NAMES = frozenset({"config", "authorized_keys", "environment", "rc"})


class ShellUnavailableError(RuntimeError):
    """The shell cannot run: no spawn helper, or no login environment."""


class ShellRefusedError(RuntimeError):
    """The run ended before the spawn; the command was not taken."""


@dataclass(frozen=True, slots=True)
class ShellOutcome:
    """What one run, poll or kill reports. ``exit_code`` is None while
    the job runs and when it was killed on timeout."""

    job_id: str | None
    running: bool
    exit_code: int | None
    output: str
    seconds: float
    timed_out: bool
    #: A detached descendant could not be verified dead after a kill.
    detached_may_remain: bool = False


@dataclass(slots=True)
class _Job:
    job_id: str
    process: asyncio.subprocess.Process
    window: OutputWindow
    reader: asyncio.Task[None]
    started: float
    #: The run that started the job; only it may poll or kill it.
    owner: str = ""
    finished_at: float | None = field(default=None)


async def _pump(stream: asyncio.StreamReader, window: OutputWindow) -> None:
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            return
        window.feed(chunk)


def ssh_private_keys(home: Path) -> tuple[Path, ...]:
    """The private key files under ``~/.ssh``, resolved.

    Subdirectories and symlinks are followed (review-424): a key in
    ``~/.ssh/work/`` or reached through a link seals at its resolved
    path, which is the path the sandbox matches. Public keys, the
    config and the agent socket stay open; everything else regular is
    treated as a key. Blocking; the caller runs it in a thread.
    """
    keys: set[Path] = set()
    visited: set[Path] = set()
    stack = [home / ".ssh"]
    while stack:
        folder = stack.pop()
        try:
            resolved = folder.resolve()
            if resolved in visited:
                continue
            visited.add(resolved)
            entries = sorted(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if name.endswith(".pub") or name in _SSH_PUBLIC_NAMES or name.startswith("known_hosts"):
                continue
            try:
                if entry.is_dir():
                    stack.append(entry)
                elif entry.is_file():
                    keys.add(entry.resolve())
            except OSError:
                continue
    return tuple(sorted(keys))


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

        ``owner`` is the calling run's id: a background job answers
        only to that run's poll and kill (review-424).
        """
        if (
            background
            and sum(job.process.returncode is None for job in self._jobs.values())
            >= _MAX_RUNNING_JOBS
        ):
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
                await asyncio.to_thread(kill_tree, job.process.pid)
                await job.process.wait()
                # Always reported: a descendant that orphaned itself
                # before the kill snapshot cannot be named or verified
                # dead (review-424).
                return await self._finish(job, timed_out=True, detached_may_remain=True)
            return await self._finish(job, timed_out=False)
        except asyncio.CancelledError:
            kill_tree(job.process.pid)
            job.reader.cancel()
            raise
        finally:
            job.reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await job.reader

    def _remember(self, job: _Job) -> None:
        self._jobs[job.job_id] = job
        finished = [known for known in self._jobs.values() if known.process.returncode is not None]
        for old in finished[: max(0, len(self._jobs) - _MAX_JOBS)]:
            old.reader.cancel()
            del self._jobs[old.job_id]

    async def poll(self, job_id: str, owner: str) -> ShellOutcome | None:
        """A job's state and output so far; ``None`` for an unknown id
        or a job another run started (review-424)."""
        job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            return None
        if job.process.returncode is None:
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
        or a job another run started (review-424)."""
        job = self._jobs.get(job_id)
        if job is None or job.owner != owner:
            return None
        was_running = job.process.returncode is None
        if was_running:
            await asyncio.to_thread(kill_tree, job.process.pid)
            await job.process.wait()
        # As on timeout: an orphaned detached descendant cannot be
        # verified dead, so a kill of a running job says so.
        return await self._finish(job, timed_out=False, detached_may_remain=was_running)
