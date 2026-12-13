"""Switching a schedule on, or retiming it, never runs a slot from the past (task 415).

A cron slot that passed while the schedule was off, or before its new
timing existed, is not due; the first slot after the change runs. A
one-off keeps running late after a pause: the owner asked for that task.
"""

from contextlib import closing
from datetime import datetime
from pathlib import Path

from maxd.schedules.due import due_slots
from maxd.schedules.models import ScheduleOut, SchedulePatch, ScheduleSpec
from maxd.schedules.slots import next_slot
from maxd.store.db import connect, initialize_database
from maxd.store.goals import ScheduleStore


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _store(tmp_path: Path) -> ScheduleStore:
    database_path = tmp_path / "max.db"
    initialize_database(database_path)
    return ScheduleStore(database_path)


def _seed(store: ScheduleStore, spec: ScheduleSpec, created_at: str, last_slot: str | None) -> str:
    """Create a schedule as if it had existed (and fired) before the test's clock."""
    row = store.create(spec, _time(created_at))
    with closing(connect(store.database_path)) as db, db:
        db.execute(
            "UPDATE schedules SET created_at=?, last_slot=? WHERE id=?",
            (created_at, last_slot, row.id),
        )
    return row.id


def _patch(store: ScheduleStore, schedule_id: str, patch: SchedulePatch, now: str) -> ScheduleOut:
    changed = store.patch(schedule_id, patch, _time(now))
    assert changed is not None
    return changed


def _first_slot_after(schedule: ScheduleOut, now: datetime) -> datetime:
    """The slot the scheduler sleeps until, as ``scheduler._delay`` picks it."""
    after = now if schedule.last_slot is None else max(now, schedule.last_slot)
    slot = next_slot(schedule, after)
    assert slot is not None
    return slot


def _assert_only_future_slots_run(schedule: ScheduleOut, now: str, first: str) -> None:
    assert due_slots([schedule], _time(now)) == []
    assert _first_slot_after(schedule, _time(now)) == _time(first)
    assert [item.at for item in due_slots([schedule], _time(first))] == [_time(first)]


def _daily(cron: str, enabled: bool) -> ScheduleSpec:
    return ScheduleSpec(prompt="Brief me", kind="cron", cron=cron, enabled=enabled)


def test_switching_a_cron_on_does_not_run_a_slot_that_passed_while_it_was_off(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    schedule_id = _seed(store, _daily("7 15 * * *", False), "2026-12-12T13:07:00+00:00", None)
    switched = _patch(store, schedule_id, SchedulePatch(enabled=True), "2026-12-12T18:07:00Z")
    _assert_only_future_slots_run(switched, "2026-12-12T18:07:00Z", "2026-12-13T15:07:00Z")


def test_resuming_a_paused_cron_does_not_run_a_slot_that_passed_while_it_was_paused(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    schedule_id = _seed(
        store, _daily("7 15 * * *", True), "2026-12-01T08:00:00+00:00", "2026-12-11T15:07:00+00:00"
    )
    _patch(store, schedule_id, SchedulePatch(enabled=False), "2026-12-12T12:00:00Z")
    resumed = _patch(store, schedule_id, SchedulePatch(enabled=True), "2026-12-12T18:07:00Z")
    _assert_only_future_slots_run(resumed, "2026-12-12T18:07:00Z", "2026-12-13T15:07:00Z")


def test_retiming_a_cron_to_an_hour_that_passed_today_waits_for_tomorrow(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    schedule_id = _seed(
        store, _daily("8 20 * * *", True), "2026-12-01T08:00:00+00:00", "2026-12-11T20:08:00+00:00"
    )
    retimed = _patch(store, schedule_id, SchedulePatch(cron="8 14 * * *"), "2026-12-12T18:08:00Z")
    _assert_only_future_slots_run(retimed, "2026-12-12T18:08:00Z", "2026-12-13T14:08:00Z")


def test_moving_a_cron_to_a_zone_where_its_hour_passed_today_waits_for_tomorrow(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    schedule_id = _seed(
        store, _daily("0 9 * * *", True), "2026-12-01T08:00:00+00:00", "2026-12-11T09:00:00+00:00"
    )
    moved = _patch(
        store, schedule_id, SchedulePatch(timezone="Europe/Istanbul"), "2026-12-12T08:30:00Z"
    )
    _assert_only_future_slots_run(moved, "2026-12-12T08:30:00Z", "2026-12-13T06:00:00Z")


def test_turning_a_one_off_into_a_cron_does_not_run_an_hour_that_passed_today(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    once = ScheduleSpec(prompt="Brief me", kind="once", run_at=_time("2026-12-13T10:00:00Z"))
    schedule_id = _seed(store, once, "2026-12-01T08:00:00+00:00", None)
    turned = _patch(
        store,
        schedule_id,
        SchedulePatch(kind="cron", cron="0 6 * * *", run_at=None),
        "2026-12-12T08:30:00Z",
    )
    _assert_only_future_slots_run(turned, "2026-12-12T08:30:00Z", "2026-12-13T06:00:00Z")


def test_resuming_a_cron_before_todays_slot_still_runs_it_today(tmp_path: Path) -> None:
    store = _store(tmp_path)
    schedule_id = _seed(
        store, _daily("7 15 * * *", True), "2026-12-01T08:00:00+00:00", "2026-12-10T15:07:00+00:00"
    )
    _patch(store, schedule_id, SchedulePatch(enabled=False), "2026-12-11T12:00:00Z")
    resumed = _patch(store, schedule_id, SchedulePatch(enabled=True), "2026-12-12T09:00:00Z")
    _assert_only_future_slots_run(resumed, "2026-12-12T09:00:00Z", "2026-12-12T15:07:00Z")


def test_editing_the_prompt_of_a_cron_keeps_a_missed_slot_due(tmp_path: Path) -> None:
    store = _store(tmp_path)
    schedule_id = _seed(
        store, _daily("7 15 * * *", True), "2026-12-01T08:00:00+00:00", "2026-12-11T15:07:00+00:00"
    )
    edited = _patch(
        store, schedule_id, SchedulePatch(prompt="Brief me now"), "2026-12-12T18:07:00Z"
    )
    due = due_slots([edited], _time("2026-12-12T18:07:00Z"))
    assert [item.at for item in due] == [_time("2026-12-12T15:07:00Z")]


def test_resuming_a_paused_one_off_still_runs_it_late(tmp_path: Path) -> None:
    store = _store(tmp_path)
    once = ScheduleSpec(prompt="Tell me", kind="once", run_at=_time("2026-12-12T09:00:00Z"))
    schedule_id = _seed(store, once, "2026-12-12T08:00:00+00:00", None)
    _patch(store, schedule_id, SchedulePatch(enabled=False), "2026-12-12T08:30:00Z")
    resumed = _patch(store, schedule_id, SchedulePatch(enabled=True), "2026-12-12T10:00:00Z")
    due = due_slots([resumed], _time("2026-12-12T10:00:00Z"))
    assert [item.at for item in due] == [_time("2026-12-12T09:00:00Z")]
