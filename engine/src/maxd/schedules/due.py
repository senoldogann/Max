"""Collapse missed schedule occurrences without reading the current clock."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.schedules.slots import latest_slot

#: How late a missed slot may start. A cron slot older than this is
#: dropped and the next slot runs instead: a morning brief that
#: would start in the evening is no longer useful. A one-off keeps
#: running late, because the owner asked for that specific task,
#: until it is this late; then it is skipped and the skip is
#: recorded as an Activity row.
CRON_LATE_LIMIT = timedelta(hours=12)
ONCE_LATE_LIMIT = timedelta(days=7)

#: The terminal error a skipped one-off records, so its Activity
#: row says why it never ran. The apps localize the code.
TOO_LATE_CODE = "too_late"
TOO_LATE_MESSAGE = "Skipped: this scheduled run was more than 7 days late."


def slot_too_late(kind: Literal["cron", "once"], slot: datetime, now: datetime) -> bool:
    """Whether a missed ``slot`` is past its late limit at ``now``.

    Exactly at the limit still runs; older than it does not.
    """
    limit = CRON_LATE_LIMIT if kind == "cron" else ONCE_LATE_LIMIT
    return now - slot > limit


def slot_after_patch(prior: ScheduleOut, spec: ScheduleSpec, now: datetime) -> datetime | None:
    """The ``last_slot`` a cron schedule keeps after a patch at ``now``.

    Switching a cron on, or changing its cron, zone or kind, marks every
    slot up to ``now`` as spent: a slot that passed while the schedule was
    off, or before its new timing existed, never runs; the first slot after
    ``now`` does. Any other patch, and every one-off, keeps
    ``prior.last_slot`` (a paused one-off still runs late).
    """
    retimed = (spec.kind, spec.cron, spec.timezone) != (prior.kind, prior.cron, prior.timezone)
    if spec.kind != "cron" or not (retimed or (spec.enabled and not prior.enabled)):
        return prior.last_slot
    latest = latest_slot(spec, now)
    if latest is None or (prior.last_slot is not None and prior.last_slot >= latest):
        return prior.last_slot
    return latest


@dataclass(frozen=True, slots=True)
class DueSlot:
    schedule: ScheduleOut
    at: datetime

    @property
    def schedule_id(self) -> str:
        return self.schedule.id

    @property
    def queue_key(self) -> str:
        # A waiting slot is replaced in place by a newer offer of the
        # same schedule, so the queue keys it by schedule alone.
        return f"schedule:{self.schedule.id}"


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
        if schedule.kind == "cron" and slot_too_late(schedule.kind, slot, now):
            # Dropped, not consumed: the next slot is the latest
            # missed one once it passes, and it runs then. A one-off
            # past its limit stays due so the launcher can record
            # the skip instead of launching it.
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
