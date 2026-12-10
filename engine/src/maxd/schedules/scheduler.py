"""A single cancellable scheduler loop, driven by UTC wall time."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol

from maxd.schedules.due import DueSlot, due_slots
from maxd.schedules.models import ScheduleOut
from maxd.schedules.slots import next_slot
from maxd.store.goals import ScheduleStore

_MAX_SLEEP_SECONDS = 60.0
_LOG = logging.getLogger(__name__)


class Clock(Protocol):
    def now(self) -> datetime: ...
    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def _delay(schedules: list[ScheduleOut], now: datetime) -> float:
    seconds = _MAX_SLEEP_SECONDS
    for schedule in schedules:
        if not schedule.enabled or (schedule.kind == "once" and schedule.last_slot is not None):
            continue
        after = now if schedule.last_slot is None else max(now, schedule.last_slot)
        slot = next_slot(schedule, after)
        if slot is not None:
            seconds = min(seconds, (slot - now).total_seconds())
    return seconds


class Scheduler:
    def __init__(self, store: ScheduleStore, fire: Callable[[DueSlot], None], clock: Clock) -> None:
        self._store = store
        self._fire = fire
        self._clock = clock

    async def run(self) -> None:
        while True:
            now = self._clock.now()
            try:
                schedules = self._store.list(None)
                for due in due_slots(schedules, now):
                    self._fire(due)
                seconds = _delay(schedules, now)
            except sqlite3.OperationalError:
                _LOG.exception("schedule_store_unavailable")
                seconds = _MAX_SLEEP_SECONDS
            await self._clock.sleep(seconds)
