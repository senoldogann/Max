"""Stop a run that outlives the wall-clock limit of its kind."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Literal

from maxd.api.run_limits import RunKind, RunLimits, limit_seconds, timed_out_message
from maxd.providers.base import Error

logger = logging.getLogger(__name__)

type StopOutcome = Literal["stopped", "unknown", "finished"]


class RunWatchdogs:
    """One timer task per in-flight run; a timer that fires ends its run as ``timed_out``.

    ``end`` is the launcher's shared Stop path, so a timeout cancels the run
    task, kills the provider child and revokes the tool token exactly like an
    owner Stop; only the terminal event differs.
    """

    def __init__(
        self, limits: RunLimits, end: Callable[[str, Error], Awaitable[StopOutcome]]
    ) -> None:
        self._limits = limits
        self._end = end
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._firing: set[str] = set()

    def arm(self, run_id: str, kind: RunKind) -> None:
        """Start the run's timer; the limit counts from now, approval waits included."""
        watchdog = asyncio.create_task(self._watch(run_id, kind))
        self._tasks[run_id] = watchdog
        watchdog.add_done_callback(partial(self._done, run_id))

    def disarm(self, run_id: str) -> None:
        """Cancel the run's timer once its run task has ended.

        A timer that already fired is ending this run itself; cancelling it
        here would stop it before it writes the terminal event.
        """
        watchdog = self._tasks.get(run_id)
        if watchdog is not None and run_id not in self._firing:
            watchdog.cancel()

    def active(self) -> tuple[asyncio.Task[None], ...]:
        """Every timer still pending or ending its run, for shutdown."""
        return tuple(self._tasks.values())

    async def _watch(self, run_id: str, kind: RunKind) -> None:
        await asyncio.sleep(limit_seconds(self._limits, kind))
        self._firing.add(run_id)
        logger.warning("run_timed_out", extra={"run_id": run_id, "kind": kind})
        await self._end(run_id, Error(code="timed_out", message=timed_out_message(kind)))

    def _done(self, run_id: str, watchdog: asyncio.Task[None]) -> None:
        if self._tasks.get(run_id) is watchdog:
            del self._tasks[run_id]
        self._firing.discard(run_id)
        if not watchdog.cancelled() and (error := watchdog.exception()) is not None:
            logger.error("run_watchdog_failed", extra={"run_id": run_id}, exc_info=error)
