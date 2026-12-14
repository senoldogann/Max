import pytest
from pydantic import ValidationError

from maxd.ideas.models import parse_ideas
from maxd.schedules.models import ScheduleSpec
from maxd.schedules.rules import counts_toward_schedule_failure, cron_respects_min_gap


@pytest.mark.parametrize(
    "cron",
    [
        "*/15 * * * *",
        "0,15,30,45 * * * *",
        "0 9 * * 1-5",
        "30 2 * * *",
        "0,30 9-17 * * 1-5",
        "45,0 9,10 * * *",
        "59 23 * * *",
        # The last and first slots are a minute apart across midnight,
        # but the matching dates never neighbour each other.
        "59,0 23,0 29 2 *",
        "59,0 23,0 * * 6",
    ],
)
def test_a_cron_at_least_fifteen_minutes_apart_respects_the_floor(cron: str) -> None:
    assert cron_respects_min_gap(cron)


@pytest.mark.parametrize(
    "cron",
    [
        "* * * * *",
        "*/14 * * * *",
        "0,14 * * * *",
        "0,14 0 29 2 *",
        # Neighbouring matching dates bring 23:59 within a minute
        # of the next day's 00:00.
        "59,0 23,0 * * *",
        "59,0 23,0 * * 6,0",
        "59,0 23,0 31,1 1,2 *",
        "not a cron",
    ],
)
def test_a_cron_closer_than_fifteen_minutes_breaks_the_floor(cron: str) -> None:
    assert not cron_respects_min_gap(cron)


def test_a_too_frequent_schedule_is_refused_with_the_wire_code() -> None:
    with pytest.raises(ValidationError) as refused:
        ScheduleSpec(prompt="Plan", kind="cron", cron="* * * * *")
    [error] = refused.value.errors(include_context=False, include_url=False)
    assert error["type"] == "cron_too_frequent"
    assert error["loc"] == ("cron",)


def test_an_idea_cannot_propose_a_too_frequent_cron() -> None:
    batch = (
        '[{"kind":"schedule","title":"Inbox","why":"Stay on top",'
        '"prompt":"Check the inbox","cron":"* * * * *"},'
        '{"kind":"chat","title":"Plan","why":"Start","prompt":"Plan the day"},'
        '{"kind":"chat","title":"Review","why":"Close","prompt":"Review the day"}]'
    )
    with pytest.raises(ValidationError):
        parse_ideas(batch)


@pytest.mark.parametrize(
    ("code", "counts"),
    [
        ("transient", False),
        ("unavailable", True),
        ("auth", False),
        ("entitlement", False),
        ("malformed", True),
        ("timed_out", True),
        ("quota", False),
        ("reset", False),
        ("interrupted", False),
        ("too_late", False),
    ],
)
def test_only_real_failures_feed_the_streak(code: str, counts: bool) -> None:
    assert counts_toward_schedule_failure(code) is counts
