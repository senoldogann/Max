from datetime import datetime

from maxd.schedules.due import DueSlot, due_slots, slot_too_late, wait_in_line
from maxd.schedules.models import ScheduleOut


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def test_latest_cron_slot_only_and_no_run_before_creation() -> None:
    schedule = ScheduleOut(
        id="weekly",
        prompt="Summarize",
        kind="cron",
        cron="0 9 * * *",
        created_at=_time("2026-12-01T10:00:00Z"),
        last_slot=None,
    )
    assert due_slots([schedule], _time("2026-12-01T10:01:00Z")) == []
    normal = due_slots([schedule], _time("2026-12-02T09:00:00Z"))
    assert [item.at for item in normal] == [_time("2026-12-02T09:00:00Z")]
    missed = due_slots([schedule], _time("2026-12-05T10:00:00Z"))
    assert [item.at for item in missed] == [_time("2026-12-05T09:00:00Z")]
    fired = schedule.model_copy(update={"last_slot": missed[0].at})
    assert due_slots([fired], _time("2026-12-05T12:00:00Z")) == []


def test_once_is_never_repeated_and_disabled_is_never_due() -> None:
    moment = _time("2026-12-10T09:00:00Z")
    schedule = ScheduleOut(
        id="once",
        prompt="Tell me",
        kind="once",
        run_at=moment,
        created_at=_time("2026-12-10T08:00:00Z"),
        last_slot=None,
    )
    assert [item.at for item in due_slots([schedule], moment)] == [moment]
    already = schedule.model_copy(update={"last_slot": moment})
    disabled = schedule.model_copy(update={"enabled": False})
    assert due_slots([already, disabled], moment) == []
    # Rescheduled after firing: the stored slot no longer equals run_at,
    # whether the new time is later or earlier than the slot that ran.
    later = already.model_copy(update={"run_at": _time("2026-12-11T09:00:00Z")})
    assert due_slots([later], moment) == []
    moved = due_slots([later], _time("2026-12-11T09:00:00Z"))
    assert [item.at for item in moved] == [_time("2026-12-11T09:00:00Z")]
    earlier = schedule.model_copy(update={"last_slot": _time("2026-12-12T09:00:00Z")})
    assert [item.at for item in due_slots([earlier], moment)] == [moment]


def test_dst_second_fold_can_catch_a_later_first_fold_wall_minute() -> None:
    schedule = ScheduleOut(
        id="fold",
        prompt="Check",
        kind="cron",
        cron="45 2 * * *",
        created_at=_time("2026-10-24T11:00:00Z"),
        last_slot=None,
        timezone="Europe/Berlin",
    )
    second_fold = _time("2026-10-25T01:10:00Z")
    assert [item.at for item in due_slots([schedule], second_fold)] == [
        _time("2026-10-25T00:45:00Z")
    ]


def _slot(schedule_id: str, at: str) -> DueSlot:
    schedule = ScheduleOut(
        id=schedule_id,
        prompt="Summarize",
        kind="cron",
        cron="0 * * * *",
        created_at=_time("2026-12-01T00:00:00Z"),
        last_slot=None,
    )
    return DueSlot(schedule, _time(at))


def test_a_waiting_schedule_keeps_its_turn_and_takes_its_newest_slot() -> None:
    a, b = _slot("a", "2026-12-10T09:00:00Z"), _slot("b", "2026-12-10T09:00:00Z")
    waiting = wait_in_line(wait_in_line((), a), b)
    assert waiting == (a, b)
    newer_a = _slot("a", "2026-12-10T10:00:00Z")
    assert wait_in_line(waiting, newer_a) == (newer_a, b)
    c = _slot("c", "2026-12-10T09:00:00Z")
    assert wait_in_line(waiting, c) == (a, b, c)


def test_a_cron_slot_more_than_twelve_hours_late_is_dropped() -> None:
    schedule = ScheduleOut(
        id="weekly",
        prompt="Summarize",
        kind="cron",
        cron="0 9 * * 1",
        created_at=_time("2026-12-01T10:00:00Z"),
        last_slot=None,
    )
    monday = _time("2026-12-07T09:00:00Z")
    # Exactly twelve hours late still runs; a second past it does not,
    # and the next slot is the following Monday's.
    at_limit = due_slots([schedule], _time("2026-12-07T21:00:00Z"))
    assert [item.at for item in at_limit] == [monday]
    assert due_slots([schedule], _time("2026-12-07T21:00:01Z")) == []
    next_week = due_slots([schedule], _time("2026-12-14T09:00:00Z"))
    assert [item.at for item in next_week] == [_time("2026-12-14T09:00:00Z")]


def test_a_one_off_stays_due_past_seven_days_so_the_skip_can_record() -> None:
    moment = _time("2026-12-10T09:00:00Z")
    schedule = ScheduleOut(
        id="once",
        prompt="Tell me",
        kind="once",
        run_at=moment,
        created_at=_time("2026-12-10T08:00:00Z"),
        last_slot=None,
    )
    assert not slot_too_late("once", moment, _time("2026-12-17T09:00:00Z"))
    assert slot_too_late("once", moment, _time("2026-12-17T09:00:01Z"))
    assert not slot_too_late("cron", moment, _time("2026-12-10T21:00:00Z"))
    assert slot_too_late("cron", moment, _time("2026-12-10T21:00:01Z"))
    # Still due: the launcher records the skip instead of launching.
    late = due_slots([schedule], _time("2026-12-20T09:00:00Z"))
    assert [item.at for item in late] == [moment]
