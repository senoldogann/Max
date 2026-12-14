"""A single cancellable scheduler loop, driven by UTC wall time."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Protocol

from maxd.schedules.due import DueSlot, due_slots
from maxd.schedules.models import ScheduleOut
from maxd.schedules.slots import next_slot
from maxd.store.goals import ScheduleStore

_MAX_SLEEP_SECONDS = 60.0
FAILURE_BACKOFF_SECONDS = 1.0
_LOG = logging.getLogger(__name__)


class Clock(Protocol):
    def now(self) -> datetime: ...
    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def _delay(schedule: ScheduleOut, now: datetime) -> float:
    spent = schedule.kind == "once" and schedule.last_slot == schedule.run_at
    if not schedule.enabled or spent:
        return _MAX_SLEEP_SECONDS
    if schedule.kind == "once" or schedule.last_slot is None:
        after = now
    else:
        after = max(now, schedule.last_slot)
    slot = next_slot(schedule, after)
    return _MAX_SLEEP_SECONDS if slot is None else (slot - now).total_seconds()


class Scheduler:
    def __init__(
        self,
        store: ScheduleStore,
        fire: Callable[[DueSlot], None],
        clock: Clock,
        changed: asyncio.Event,
        check_builtin: Callable[[datetime], Awaitable[None]],
        failure_backoff_seconds: float,
    ) -> None:
        self._store = store
        self._fire = fire
        self._clock = clock
        self._changed = changed
        self._check_builtin = check_builtin
        self._failure_backoff_seconds = failure_backoff_seconds
        self._loop_failures_logged: set[tuple[str, str]] = set()

    def _log_loop_failure(self, where: str, error: Exception) -> None:
        """Log one loop failure per place and exception type, not once per tick."""
        key = (where, type(error).__name__)
        if key in self._loop_failures_logged:
            return
        self._loop_failures_logged.add(key)
        _LOG.error(
            "scheduler_loop_failed",
            extra={"where": where, "error_type": type(error).__name__},
            exc_info=error,
        )

    def hold_paused(self) -> bool:
        """Whether the scheduler-wide hold is on.

        A read that fails counts as held: starting work the owner paused
        is worse than waiting one tick, and the failure is logged.
        """
        try:
            return self._store.scheduler_hold().paused
        except Exception:
            _LOG.exception("scheduler_hold_unavailable")
            return True

    def _tick(self, now: datetime, paused: bool) -> float:
        # Read the hold again here, not only in ``run``: an owner who sets
        # it while this iteration awaited the built-in checks must not have
        # a slot fire after the request already answered (review 400, item 2).
        if paused or self.hold_paused():
            return _MAX_SLEEP_SECONDS
        try:
            schedules = self._store.list(None)
        except Exception:
            _LOG.exception("schedule_store_unavailable")
            return _MAX_SLEEP_SECONDS

        due: list[DueSlot] = []
        seconds = _MAX_SLEEP_SECONDS
        for schedule in schedules:
            try:
                due.extend(due_slots([schedule], now))
                seconds = min(seconds, _delay(schedule, now))
            except Exception:
                _LOG.exception("schedule_slot_failed", extra={"schedule_id": schedule.id})
        if due and self.hold_paused():
            # The second read of this tick, right before firing: everything
            # above may have taken time.
            return seconds
        for item in sorted(due, key=lambda item: (item.at, item.schedule.id)):
            try:
                self._fire(item)
            except Exception:
                _LOG.exception("schedule_fire_failed", extra={"schedule_id": item.schedule.id})
        return seconds

    async def _wait(self, seconds: float) -> None:
        tasks = (
            asyncio.create_task(self._clock.sleep(seconds)),
            asyncio.create_task(self._changed.wait()),
        )
        try:
            finished, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def run(self) -> None:
        while True:
            # Clear before reading committed state. A change after the snapshot
            # starts stays set until the next iteration, even if no waiter yet.
            self._changed.clear()
            try:
                now = self._clock.now()
            except Exception as error:
                self._log_loop_failure("clock", error)
                await asyncio.sleep(self._failure_backoff_seconds)
                continue
            # The hold pauses the whole scheduler, builtins included.
            # Slots keep their last_slot while held, so releasing fires
            # the latest missed one (due_slots collapses the rest).
            paused = self.hold_paused()
            if not paused:
                try:
                    await self._check_builtin(now)
                except Exception as error:
                    # One builtin failure must not stop due schedules firing.
                    self._log_loop_failure("check_builtin", error)
            try:
                await self._wait(self._tick(now, paused))
            except Exception as error:
                # A failing clock sleep must not kill the loop either; the
                # next iteration still ticks. Back off on the real clock so
                # a permanently broken sleep cannot spin.
                self._log_loop_failure("wait", error)
                await asyncio.sleep(self._failure_backoff_seconds)
