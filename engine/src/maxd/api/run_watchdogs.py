"""Stop a run that outlives the wall-clock limit of its kind."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Literal

from maxd.api.run_limits import (
    OWNER_HOLD_CEILING_MINUTES,
    RunKind,
    RunLimits,
    limit_seconds,
    owner_hold_expired_message,
    timed_out_message,
)
from maxd.live.handoff import OwnerControl
from maxd.providers.base import Error

logger = logging.getLogger(__name__)

type StopOutcome = Literal["stopped", "unknown", "finished"]


class RunWatchdogs:
    """One timer task per in-flight run; a timer that fires ends its run.

    ``end`` is the launcher's shared Stop path, so a timeout cancels the run
    task, kills the provider child and revokes the tool token exactly like an
    owner Stop; only the terminal event differs.

    While the owner holds a run's control its limit pauses (task 597): the
    run is waiting on the owner, not working. The hold itself is bounded by
    ``hold_ceiling_seconds`` of continuous hold, counted from when the hold
    began on the board; past it the run ends as ``owner_hold_expired``, not
    ``timed_out``. Without a board (tests that never hold a run) the timer
    is the plain sleep it always was.
    """

    def __init__(
        self,
        limits: RunLimits,
        end: Callable[[str, Error], Awaitable[StopOutcome]],
        control: OwnerControl | None = None,
        hold_ceiling_seconds: float = OWNER_HOLD_CEILING_MINUTES * 60,
    ) -> None:
        self._limits = limits
        self._end = end
        self._control = control
        self._hold_ceiling_seconds = hold_ceiling_seconds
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
        if self._control is None:
            await asyncio.sleep(limit_seconds(self._limits, kind))
            await self._fire(run_id, kind)
            return
        control = self._control
        remaining = limit_seconds(self._limits, kind)
        while True:
            generation = control.generation
            state = control.get(run_id)
            if state.ended or control.closed:
                return
            now = control.now()
            if state.owners:
                held_since = state.held_since if state.held_since is not None else now
                ceiling_at = held_since + self._hold_ceiling_seconds
                if now >= ceiling_at:
                    await self._fire_hold_expired(run_id)
                    return
                # Paused: sleep until the board changes or the ceiling.
                await control.wait_change(generation, ceiling_at, run_id)
                continue
            deadline = now + remaining
            await control.wait_change(generation, deadline, run_id)
            # Charge only the unheld time that passed; a wake for another
            # run's hold, or this run's take-over, re-reads the state.
            remaining -= max(0.0, control.now() - now)
            state = control.get(run_id)
            if remaining <= 0 and not state.owners and not state.ended:
                await self._fire(run_id, kind)
                return

    async def _fire(self, run_id: str, kind: RunKind) -> None:
        self._firing.add(run_id)
        logger.warning("run_timed_out", extra={"run_id": run_id, "kind": kind})
        await self._end(run_id, Error(code="timed_out", message=timed_out_message(kind)))

    async def _fire_hold_expired(self, run_id: str) -> None:
        self._firing.add(run_id)
        logger.warning("run_owner_hold_expired", extra={"run_id": run_id})
        await self._end(
            run_id, Error(code="owner_hold_expired", message=owner_hold_expired_message())
        )

    def _done(self, run_id: str, watchdog: asyncio.Task[None]) -> None:
        if self._tasks.get(run_id) is watchdog:
            del self._tasks[run_id]
        self._firing.discard(run_id)
        if not watchdog.cancelled() and (error := watchdog.exception()) is not None:
            logger.error("run_watchdog_failed", extra={"run_id": run_id}, exc_info=error)
