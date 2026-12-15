"""One run-owned PTY lifetime, independent of how the approved helper was started."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from maxd.shell.pty_channel import PtyChannel

logger = logging.getLogger(__name__)


class PtySessionUnavailable(RuntimeError):
    """The session cannot be used by this run."""


class PtySession:
    """Bind the byte transport to one run and share one stop operation.

    This layer starts no process and is not an agent API. The caller must
    enforce the command gate before each operation and provide the
    approved helper's bounded stop-and-reap callback. ``live`` is a
    synchronous, in-process run-liveness check, not a policy lookup.
    """

    def __init__(
        self,
        channel: PtyChannel,
        *,
        owner_run: str,
        live: Callable[[], bool],
        stop: Callable[[], Awaitable[None]],
    ) -> None:
        self._channel = channel
        self._owner_run = owner_run
        self._live = live
        self._stop = stop
        self._closing: asyncio.Task[None] | None = None

    def _check(self, run_id: str) -> None:
        if run_id != self._owner_run or self._closing is not None or not self._live():
            raise PtySessionUnavailable("This terminal session is not available to the run.")

    def read(self, run_id: str, limit: int) -> bytes | None:
        self._check(run_id)
        return self._channel.read(limit)

    def write(self, run_id: str, data: bytes) -> int:
        self._check(run_id)
        return self._channel.write(data)

    async def close(self) -> None:
        """Reject further I/O as the helper stops, then close the transport.

        One cancelled caller does not cancel cleanup. The same task and
        its outcome are shared by every subsequent waiter.
        """
        if self._closing is None:
            self._closing = asyncio.create_task(self._close_once())
            self._closing.add_done_callback(_report_cleanup_failure)
        await asyncio.shield(self._closing)

    async def _close_once(self) -> None:
        # Keep the master until the stopper finishes: a hangup can
        # otherwise make the helper lose its child before reaping it.
        try:
            await self._stop()
        finally:
            self._channel.close()


def _report_cleanup_failure(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and (error := task.exception()) is not None:
        # A caller may have cancelled its wait. Never log terminal bytes,
        # work directories or exception text from the underlying helper.
        logger.error("pty_session_cleanup_failed", extra={"error_type": type(error).__name__})
