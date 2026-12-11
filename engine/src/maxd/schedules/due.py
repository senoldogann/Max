"""Collapse missed schedule occurrences without reading the current clock."""

from dataclasses import dataclass
from datetime import datetime

from maxd.schedules.models import ScheduleOut
from maxd.schedules.slots import latest_slot


@dataclass(frozen=True, slots=True)
class DueSlot:
    schedule: ScheduleOut
    at: datetime


def due_slots(schedules: list[ScheduleOut], now: datetime) -> list[DueSlot]:
    due: list[DueSlot] = []
    for schedule in schedules:
        if not schedule.enabled:
            continue
        slot = latest_slot(schedule, now)
        if slot is None:
            continue
        # A one-off is spent only at its current run_at: a stored slot from
        # an earlier (or later) time means it was rescheduled since firing.
        if schedule.kind == "once":
            if schedule.last_slot == slot:
                continue
        elif schedule.last_slot is not None and slot <= schedule.last_slot:
            continue
        if schedule.kind == "cron" and slot <= schedule.created_at:
            continue
        due.append(DueSlot(schedule, slot))
    return sorted(due, key=lambda item: (item.at, item.schedule.id))


def wait_in_line(waiting: tuple[DueSlot, ...], due: DueSlot) -> tuple[DueSlot, ...]:
    """Queue ``due`` behind the slots already waiting.

    A schedule waits at most once: a newer offer of a waiting schedule
    replaces its slot where it stands, so the latest snapshot runs and its
    turn is kept.
    """
    if any(item.schedule.id == due.schedule.id for item in waiting):
        return tuple(due if item.schedule.id == due.schedule.id else item for item in waiting)
    return (*waiting, due)
