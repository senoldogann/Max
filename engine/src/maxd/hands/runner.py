"""Start and stop shell commands: the side effects of the shell (task 321).

Every command runs as ``helper sandbox-exec -p <profile> /bin/zsh -c <line>``
in a new session, with stdin on /dev/null and stderr merged into stdout. The
helper disclaims responsibility, so the command never inherits MaxAgent's
privacy grants. On a timeout or a cancel the whole process group is killed.
"""

import asyncio
import contextlib
import os
import signal
import time
from dataclasses import dataclass
from pathlib import Path

from maxd.hands.output import OutputWindow

#: How long the reader may drain what a command printed after it ended.
_DRAIN_GRACE_SECONDS = 0.4
_CHUNK = 65536


class ShellStartError(RuntimeError):
    """The command could not be started (a missing helper, a bad folder)."""


@dataclass(frozen=True, slots=True)
class Ended:
    """How a command ended: its exit code (``None`` when killed), its time, a timeout."""

    code: int | None
    seconds: float
    timed_out: bool


@dataclass(frozen=True, slots=True)
class Running:
    """One started command and the reader that fills its window."""

    process: asyncio.subprocess.Process
    window: OutputWindow
    reader: asyncio.Task[None]
    started: float


def kill_group(pid: int) -> None:
    """SIGKILL the process group ``pid`` leads.

    A group with nothing left alive answers ESRCH, or EPERM on macOS while
    its exited members are not reaped; neither may replace a cancellation
    that arrives just as the command ends.
    """
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, signal.SIGKILL)


async def _pump(stream: asyncio.StreamReader, window: OutputWindow) -> None:
    while chunk := await stream.read(_CHUNK):
        window.feed(chunk)


async def start(words: tuple[str, ...], command: str, cwd: Path, env: dict[str, str]) -> Running:
    """Start ``command`` in zsh behind ``words`` (the helper and the sandbox)."""
    try:
        process = await asyncio.create_subprocess_exec(
            *words,
            "/bin/zsh",
            "-c",
            command,
            cwd=str(cwd),
            env=env,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as error:
        raise ShellStartError(f"{type(error).__name__}: {error.strerror or error}") from error
    stream = process.stdout
    if stream is None:
        kill_group(process.pid)
        raise ShellStartError("the command has no output pipe")
    window = OutputWindow()
    reader = asyncio.create_task(_pump(stream, window))
    return Running(process, window, reader, time.monotonic())


async def finish(running: Running, timeout_seconds: float) -> Ended:
    """Wait for ``running`` at most ``timeout_seconds``, then kill its group.

    A cancel kills the group too, so a stopped run leaves nothing behind.
    """
    process = running.process
    timed_out = False
    try:
        try:
            await asyncio.wait_for(process.wait(), timeout=timeout_seconds)
        except TimeoutError:
            timed_out = True
            kill_group(process.pid)
            await process.wait()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(asyncio.shield(running.reader), timeout=_DRAIN_GRACE_SECONDS)
    finally:
        if process.returncode is None:
            kill_group(process.pid)
        running.reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await running.reader
    seconds = time.monotonic() - running.started
    return Ended(None if timed_out else process.returncode, seconds, timed_out)


async def read_login_env(words: tuple[str, ...], timeout_seconds: float) -> dict[str, str]:
    """The environment a login zsh has (PATH from Homebrew, uv…), read behind ``words``."""
    process = await asyncio.create_subprocess_exec(
        *words,
        "/bin/zsh",
        "-lc",
        "env -0",
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout_seconds)
    except TimeoutError as error:
        kill_group(process.pid)
        await process.wait()
        raise ShellStartError(
            f"reading the login environment timed out after {timeout_seconds:.0f}s"
        ) from error
    if process.returncode != 0:
        detail = stderr.decode("utf-8", errors="replace")[:500]
        raise ShellStartError(
            f"reading the login environment failed (exit {process.returncode}): {detail}"
        )
    return parse_env(stdout)


def parse_env(raw: bytes) -> dict[str, str]:
    """``env -0`` output as a mapping; entries without a name are skipped."""
    env: dict[str, str] = {}
    for entry in raw.decode("utf-8", errors="replace").split("\0"):
        name, separator, value = entry.partition("=")
        if separator and name:
            env[name] = value
    return env
