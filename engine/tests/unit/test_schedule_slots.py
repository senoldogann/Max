from datetime import datetime

import pytest

from maxd.schedules.models import ScheduleSpec
from maxd.schedules.slots import latest_slot, next_slot


@pytest.mark.parametrize(
    ("zone", "cron", "after", "expected"),
    [
        # 02:30 does not exist on 29 March 2026 in Berlin; it runs at
        # 03:00 CEST, the next valid minute, not the next day.
        ("Europe/Berlin", "30 2 * * *", "2026-03-28T02:00:00+00:00", "2026-03-29T01:00:00+00:00"),
        ("Europe/Berlin", "30 2 * * *", "2026-10-25T00:30:00+00:00", "2026-10-26T01:30:00+00:00"),
        ("Europe/Berlin", "30 2 * * *", "2026-10-25T00:00:00+00:00", "2026-10-25T00:30:00+00:00"),
        ("Europe/Istanbul", "0 9 * * *", "2026-03-28T06:00:00+00:00", "2026-03-29T06:00:00+00:00"),
        ("Europe/Istanbul", "30 3 * * *", "2015-03-28T02:00:00+00:00", "2015-03-29T01:00:00+00:00"),
        ("Etc/UTC", "0 9 * * 1-5", "2026-12-11T09:00:00+00:00", "2026-12-14T09:00:00+00:00"),
    ],
)
def test_cron_slots_use_local_wall_time(zone: str, cron: str, after: str, expected: str) -> None:
    schedule = ScheduleSpec(prompt="Plan the day", kind="cron", cron=cron, timezone=zone)
    assert next_slot(schedule, datetime.fromisoformat(after)) == datetime.fromisoformat(expected)


def test_once_is_strictly_after_and_disabled_never_runs() -> None:
    run = datetime.fromisoformat("2026-12-11T12:00:00+00:00")
    now = datetime.fromisoformat("2026-12-11T10:00:00+00:00")
    schedule = ScheduleSpec(prompt="Tell me", kind="once", run_at=run)
    assert next_slot(schedule, now) == run
    assert next_slot(schedule, run) is None
    assert next_slot(schedule.model_copy(update={"enabled": False}), now) is None


def test_a_skipped_minute_is_the_latest_slot_at_the_next_valid_minute() -> None:
    schedule = ScheduleSpec(
        prompt="Plan the day", kind="cron", cron="30 2 * * *", timezone="Europe/Berlin"
    )
    before = datetime.fromisoformat("2026-03-29T00:59:00+00:00")
    at = datetime.fromisoformat("2026-03-29T01:00:00+00:00")
    assert latest_slot(schedule, before) == datetime.fromisoformat("2026-03-28T01:30:00+00:00")
    assert latest_slot(schedule, at) == at


def test_every_skipped_minute_of_the_hour_collapses_to_one_slot() -> None:
    schedule = ScheduleSpec(
        prompt="Plan the day", kind="cron", cron="*/15 2 * * *", timezone="Europe/Berlin"
    )
    first_valid = datetime.fromisoformat("2026-03-29T01:00:00+00:00")
    assert next_slot(schedule, datetime.fromisoformat("2026-03-29T00:00:00+00:00")) == first_valid
    # Strictly after that run, the next slot is the next day's 02:00.
    assert next_slot(schedule, first_valid) == datetime.fromisoformat("2026-03-30T00:00:00+00:00")
