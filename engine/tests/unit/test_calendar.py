"""Unit tests for the calendar and reminder rules (tasks 286 and 441).

Everything here is a pure function over plain values; the handlers that call
EventKit live in ``test_calendar_tools.py``.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from maxd.calendar.logic import (
    CalendarEvent,
    Reminder,
    ReminderPlan,
    access_error,
    authorization_state,
    due_text,
    format_events,
    format_reminders,
    moment_text,
    parse_range,
    plan_event,
    plan_reminder,
)

_ZONE = ZoneInfo("Europe/Istanbul")


def _event(title: str, start: datetime, hours: float, all_day: bool) -> CalendarEvent:
    return CalendarEvent(title, start, start + timedelta(hours=hours), all_day, "Work", None)


def test_parse_range_reads_dates_as_local_midnight_and_naive_datetimes_in_zone() -> None:
    start, end = parse_range("2026-12-12", "2026-12-13T09:30", _ZONE)
    assert start == datetime(2026, 12, 12, tzinfo=_ZONE)
    assert end == datetime(2026, 12, 13, 9, 30, tzinfo=_ZONE)


def test_parse_range_keeps_an_explicit_offset() -> None:
    start, _ = parse_range("2026-12-12T09:00+00:00", "2026-12-13", _ZONE)
    assert start == datetime(2026, 12, 12, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    ("from_text", "to_text"),
    [
        ("tomorrow", "2026-12-13"),
        ("2026-12-12", "next week"),
        ("2026-12-13", "2026-12-12"),
        ("2026-12-12", "2026-12-12"),
        ("2026-01-01", "2027-06-01"),
    ],
)
def test_parse_range_rejects_unusable_ranges(from_text: str, to_text: str) -> None:
    with pytest.raises(ValueError, match=r".+"):
        parse_range(from_text, to_text, _ZONE)


def test_format_events_sorts_and_names_all_day_and_location() -> None:
    later = _event("Lunch", datetime(2026, 12, 12, 9, tzinfo=UTC), 1, False)
    holiday = _event("Holiday", datetime(2026, 12, 11, 21, tzinfo=UTC), 24, True)
    placed = CalendarEvent(
        "Dentist",
        datetime(2026, 12, 12, 12, tzinfo=UTC),
        datetime(2026, 12, 12, 13, tzinfo=UTC),
        False,
        "Personal",
        "Clinic",
    )
    text = format_events((placed, later, holiday), _ZONE)
    assert text.splitlines() == [
        "- 2026-12-12 all day Holiday (Work)",
        "- 2026-12-12 12:00-13:00 Lunch (Work)",
        "- 2026-12-12 15:00-16:00 Dentist (Personal) @ Clinic",
    ]
    assert format_events((), _ZONE) == "No events in that range."


def test_format_reminders_puts_overdue_first_and_undated_last() -> None:
    now = datetime(2026, 12, 12, 12, tzinfo=_ZONE)
    reminders = (
        Reminder("Someday", None, "Inbox"),
        Reminder("Later", now + timedelta(days=1), "Inbox"),
        Reminder("Late", now - timedelta(hours=1), "Work"),
    )
    assert format_reminders(reminders, now, _ZONE).splitlines() == [
        "- Late (Work), due 2026-12-12 11:00 (overdue)",
        "- Later (Inbox), due 2026-12-13 12:00",
        "- Someday (Inbox)",
    ]
    assert format_reminders((), now, _ZONE) == "No open reminders."


def test_authorization_states_and_access_errors_name_the_pane() -> None:
    assert [authorization_state(status) for status in range(6)] == [
        "not_asked",
        "restricted",
        "denied",
        "granted",
        "write_only",
        "granted",
    ]
    assert "Privacy & Security → Calendars, for MaxAgent" in access_error("calendar", "denied")
    assert "Privacy & Security → Reminders, for MaxAgent" in access_error("reminders", "denied")
    assert "restricted" in access_error("calendar", "restricted")
    assert "full access" in access_error("reminders", "write_only")


def test_plan_event_fills_a_one_hour_end_and_reads_a_bare_date_as_midnight() -> None:
    timed = plan_event("Dentist", "2026-12-17T15:00", "", False, "", "", _ZONE)
    assert timed.start == datetime(2026, 12, 17, 15, tzinfo=_ZONE)
    assert timed.end == datetime(2026, 12, 17, 16, tzinfo=_ZONE)
    assert timed.title == "Dentist"
    assert timed.location is None
    assert timed.calendar == ""

    whole_day = plan_event("Holiday", "2026-12-17", "", True, "  ", "", _ZONE)
    assert whole_day.start == datetime(2026, 12, 17, tzinfo=_ZONE)
    assert whole_day.end == datetime(2026, 12, 18, tzinfo=_ZONE)
    assert whole_day.location is None


def test_plan_event_keeps_an_explicit_end_and_trims_the_names() -> None:
    plan = plan_event(
        "  Lunch  ",
        "2026-12-17T12:00",
        "2026-12-17T13:30",
        False,
        "  Cafe  ",
        "  Work  ",
        _ZONE,
    )
    assert plan.title == "Lunch"
    assert plan.end - plan.start == timedelta(minutes=90)
    assert plan.location == "Cafe"
    assert plan.calendar == "Work"


@pytest.mark.parametrize(
    ("title", "start", "end", "all_day"),
    [
        ("   ", "2026-12-17T15:00", "", False),
        ("Dentist", "next Thursday", "", False),
        ("Dentist", "2026-12-17T15:00", "2026-12-17T15:00", False),
        ("Dentist", "2026-12-17T15:00", "2026-12-17T14:00", False),
        ("Dentist", "2026-01-01", "2027-06-01", False),
        ("x" * 201, "2026-12-17T15:00", "", False),
    ],
)
def test_plan_event_rejects_unusable_events(
    title: str, start: str, end: str, all_day: bool
) -> None:
    with pytest.raises(ValueError, match=r".+"):
        plan_event(title, start, end, all_day, "", "", _ZONE)


def test_plan_reminder_allows_no_due_date_and_trims_the_list() -> None:
    undated = plan_reminder("  Buy milk ", "", "  ", _ZONE)
    assert undated == ReminderPlan("Buy milk", None, "")
    dated = plan_reminder("Call the clinic", "2026-12-18T09:00", " Health ", _ZONE)
    assert dated.due == datetime(2026, 12, 18, 9, tzinfo=_ZONE)
    assert dated.list_name == "Health"
    with pytest.raises(ValueError, match=r".+"):
        plan_reminder("Bad", "soon", "", _ZONE)
    with pytest.raises(ValueError, match=r".+"):
        plan_reminder("Buy milk", "", "l" * 201, _ZONE)


def test_moment_and_due_text_read_in_the_owner_zone() -> None:
    start = datetime(2026, 12, 17, 12, tzinfo=UTC)
    assert moment_text(start, start + timedelta(minutes=60), False, _ZONE) == (
        "2026-12-17 15:00-16:00"
    )
    assert moment_text(start, start + timedelta(days=2), False, _ZONE) == (
        "2026-12-17 15:00 to 2026-12-19 15:00"
    )
    assert moment_text(start, start + timedelta(days=1), True, _ZONE) == "2026-12-17 all day"
    assert due_text(start, _ZONE) == "2026-12-17 15:00"
