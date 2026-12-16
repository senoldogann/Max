"""Dormant Mac helper integration for one fixed, non-interpreting echo fixture."""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from pathlib import Path

from maxd.shell.pty_channel import PtyChannel
from maxd.shell.pty_session import PtySession, PtySessionUnavailable
from maxd.shell.sandbox import SANDBOX_EXEC, sandbox_profile, ssh_private_keys

logger = logging.getLogger(__name__)
_ECHO = "/bin/cat"
_REAP_SECONDS = 2.0


async def open_echo_host(
    helper: str,
    home: Path,
    data_dir: Path,
    *,
    owner_run: str,
    live: Callable[[], bool],
    approved: Callable[[], bool],
) -> PtySession:
    """Open the fixed echo fixture through the bundled helper; no command is accepted."""
    if not live():
        raise PtySessionUnavailable("This terminal session is not available to the run.")
    keys = await asyncio.to_thread(ssh_private_keys, home)
    profile = sandbox_profile(home, data_dir, keys, tainted=True)
    opening = asyncio.create_task(_open(helper, home, profile, owner_run, live, approved))
    try:
        return await asyncio.shield(opening)
    except asyncio.CancelledError:
        try:
            session = await _settle(opening)
            await _settle(asyncio.create_task(session.close()))
        except Exception as error:
            logger.error("pty_open_cleanup_failed", extra={"error_type": type(error).__name__})
        raise


async def _settle[T](task: asyncio.Task[T]) -> T:
    while not task.done():
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            continue
    return task.result()


async def _open(
    helper: str,
    home: Path,
    profile: str,
    owner_run: str,
    live: Callable[[], bool],
    approved: Callable[[], bool],
) -> PtySession:
    if not live() or not await asyncio.to_thread(approved) or not live():
        raise PtySessionUnavailable("This terminal session is not available to the run.")
    channel = PtyChannel.open()
    process: asyncio.subprocess.Process | None = None
    try:
        slave = channel.slave_fd
        process = await asyncio.create_subprocess_exec(
            helper,
            "--pty",
            "--",
            SANDBOX_EXEC,
            "-p",
            profile,
            _ECHO,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            cwd=home,
            env={"PATH": "/usr/bin:/bin", "HOME": str(home), "TERM": "dumb"},
            start_new_session=True,
        )
        channel.close_slave()
        if not live() or not await asyncio.to_thread(approved) or not live():
            raise PtySessionUnavailable("This terminal session is not available to the run.")
        return PtySession(channel, owner_run=owner_run, live=live, stop=lambda: _stop_echo(process))
    except BaseException:
        try:
            if process is not None:
                await _stop_echo(process)
        finally:
            channel.close()
        raise


async def _stop_echo(process: asyncio.subprocess.Process) -> None:
    if process.returncode is None:
        # The helper forwards SIGTERM and waits for its only child.
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
    try:
        status = await asyncio.wait_for(process.wait(), _REAP_SECONDS)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await asyncio.wait_for(process.wait(), _REAP_SECONDS)
        raise PtySessionUnavailable(
            "The terminal helper stopped, but child cleanup is unverified."
        ) from None
    if status not in (0, 143):
        raise PtySessionUnavailable("The terminal helper did not confirm child cleanup.")
