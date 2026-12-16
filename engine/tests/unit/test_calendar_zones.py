"""Calendar days in the queried day's own time zone, and all-day spans (task 730)."""

import asyncio
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.calendar import CalendarTools
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.calendar.logic import (
    CalendarEvent,
    CreatedEvent,
    CreatedReminder,
    EventPlan,
    Reminder,
    ReminderPlan,
    format_events,
)
from support.gates import FullAutoGate

_RUN = RunContext("current-run", "full_auto", None, "fixture-chat", ConversationTaint(False))


class _RangeReader:
    """Answers like EventKit: only the events overlapping the asked range."""

    def __init__(self, events: tuple[CalendarEvent, ...], reminders: tuple[Reminder, ...]) -> None:
        self._events = events
        self._reminders = reminders

    def events(self, start: datetime, end: datetime) -> tuple[CalendarEvent, ...]:
        return tuple(event for event in self._events if event.start < end and event.end > start)

    def reminders(self) -> tuple[Reminder, ...]:
        return self._reminders


class _ReadOnlyWriter:
    """These tests only read; a write here is a bug in the test."""

    def create_event(self, plan: EventPlan) -> CreatedEvent:
        raise AssertionError("the zone tests never write")

    def create_reminder(self, plan: ReminderPlan) -> CreatedReminder:
        raise AssertionError("the zone tests never write")


def _utc(day: date, hour: int, minute: int, zone: ZoneInfo) -> datetime:
    """A wall-clock moment in ``zone``, stored in UTC as EventKit hands it over."""
    return datetime.combine(day, time(hour, minute), tzinfo=zone).astimezone(UTC)


def _timed(title: str, start: datetime, minutes: int) -> CalendarEvent:
    return CalendarEvent(title, start, start + timedelta(minutes=minutes), False, "Work", None)


def _call(reader: _RangeReader, tool: str, arguments: JsonObject) -> ToolResult:
    tools = CalendarTools(FullAutoGate(), reader, _ReadOnlyWriter(), lambda run: False).registry()
    return asyncio.run(tools.call(_RUN, tool, arguments))


@pytest.mark.parametrize(
    ("zone_name", "day"),
    [
        ("Europe/Helsinki", date(2027, 7, 1)),  # summer day
        ("Europe/Helsinki", date(2027, 1, 15)),  # winter day
        ("Australia/Sydney", date(2027, 7, 1)),  # winter day
        ("Australia/Sydney", date(2027, 1, 15)),  # summer day
    ],
)
def test_a_day_is_read_and_labelled_in_its_own_offset_not_todays(
    monkeypatch: pytest.MonkeyPatch, zone_name: str, day: date
) -> None:
    """Found by dot's audit of main d7a237a5 (task 730).

    The tools took today's fixed UTC offset, so on Helsinki winter time a
    query for 2027-07-01 dropped a 00:15 event, showed 09:00 as 08:00 and
    took the next day's 00:30 as 23:30. Each zone is queried on a day in both
    its DST states, so whatever the real date, one side crosses a change.
    """
    monkeypatch.setenv("TZ", zone_name)
    zone = ZoneInfo(zone_name)
    events = (
        _timed("Early", _utc(day, 0, 15, zone), 30),
        _timed("Standup", _utc(day, 9, 0, zone), 60),
        _timed("Tomorrow", _utc(day + timedelta(days=1), 0, 30, zone), 30),
    )
    reminders = (Reminder("Call", _utc(day, 9, 0, zone), "Inbox"),)
    reader = _RangeReader(events, reminders)
    following = day + timedelta(days=1)
    arguments: JsonObject = {"from": day.isoformat(), "to": following.isoformat()}

    result = _call(reader, "calendar_events", arguments)

    assert not result.is_error, result.text
    lines = [line for line in result.text.splitlines() if line.startswith("- ")]
    assert lines == [
        f"- {day} 00:15-00:45 Early (Work)",
        f"- {day} 09:00-10:00 Standup (Work)",
    ]
    listed = _call(reader, "reminders_list", {})
    assert not listed.is_error, listed.text
    assert f"- Call (Inbox), due {day} 09:00" in listed.text


def test_an_unreadable_zone_is_an_error_not_a_guess(monkeypatch: pytest.MonkeyPatch) -> None:
    """Found by dot's audit of main d7a237a5 (task 730): no offset stands in for a zone."""
    monkeypatch.setenv("TZ", "Mars/Olympus")
    reader = _RangeReader((), ())
    result = _call(reader, "calendar_events", {"from": "2027-07-01", "to": "2027-07-02"})
    assert result.is_error
    assert "time zone could not be read" in result.text
    assert _call(reader, "reminders_list", {}).is_error


def _all_day(title: str, first: date, end: datetime, zone: ZoneInfo) -> CalendarEvent:
    start = datetime.combine(first, time(), tzinfo=zone).astimezone(UTC)
    return CalendarEvent(title, start, end.astimezone(UTC), True, "Home", None)


def test_a_three_day_absence_names_its_last_day() -> None:
    """Found by dot's audit of main d7a237a5 (task 730).

    Every all-day event printed only its first day, so a one-day and a
    three-day absence read the same. EventKit ends one at the last day's
    23:59:59 or the next midnight; both read the same, also across DST.
    """
    zone = ZoneInfo("Europe/Helsinki")
    first = date(2027, 3, 27)  # Helsinki moves its clocks on 2027-03-28

    def at(day: int, hour: int, minute: int, second: int) -> datetime:
        return datetime(2027, 3, day, hour, minute, second, tzinfo=zone)

    events = (
        _all_day("Sick", first, at(27, 23, 59, 59), zone),
        _all_day("Away", first, at(29, 23, 59, 59), zone),
        _all_day("Trip", first, at(30, 0, 0, 0), zone),
        _all_day("Rest", first, at(28, 0, 0, 0), zone),
    )
    lines = format_events(events, zone).splitlines()
    assert sorted(lines) == [
        "- 2027-03-27 all day Rest (Home)",
        "- 2027-03-27 all day Sick (Home)",
        "- 2027-03-27 to 2027-03-29 all day Away (Home)",
        "- 2027-03-27 to 2027-03-29 all day Trip (Home)",
    ]
