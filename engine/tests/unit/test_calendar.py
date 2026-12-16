"""Unit tests for the calendar and reminder rules (tasks 286 and 441).

The rules and the EventKit adapter are tested over plain values and a fake
store; the tools that call them live in ``test_calendar_tools.py``.
"""

import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.calendar import adapter as calendar_adapter
from maxd.calendar.adapter import (
    CalendarAccessError,
    CalendarUnavailable,
    EventKitCalendar,
    request_access,
)
from maxd.calendar.logic import (
    AuthorizationState,
    CalendarEvent,
    CalendarKind,
    Deadline,
    Reminder,
    ReminderPlan,
    access_error,
    access_outcome,
    authorization_state,
    due_text,
    format_events,
    format_reminders,
    moment_text,
    outcome_error,
    parse_range,
    plan_event,
    plan_reminder,
)

_RUN = RunContext("current-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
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


def test_a_multi_day_all_day_event_names_its_first_and_last_day() -> None:
    """Found by review-429: an all-day event over several days read as its
    first day only. The end is exclusive midnight from a plan and the last
    day's 23:59:59 from EventKit; both name the same last day."""
    first = datetime(2026, 12, 17, tzinfo=_ZONE)
    assert moment_text(first, first + timedelta(days=1), True, _ZONE) == "2026-12-17 all day"
    assert moment_text(first, first + timedelta(days=3), True, _ZONE) == (
        "2026-12-17 to 2026-12-19 all day"
    )
    last_second = datetime(2026, 12, 19, 23, 59, 59, tzinfo=_ZONE)
    assert moment_text(first, last_second, True, _ZONE) == "2026-12-17 to 2026-12-19 all day"


def test_access_outcome_names_granted_refused_and_unanswered() -> None:
    """Task 522 (audit D16): a prompt nobody answered is not a refusal."""
    assert access_outcome(True) == "granted"
    assert access_outcome(False) == "refused"
    assert access_outcome(None) == "unanswered"
    assert outcome_error("calendar", "granted") is None
    refused = outcome_error("calendar", "refused")
    unanswered = outcome_error("calendar", "unanswered")
    assert refused is not None and "Privacy & Security → Calendars" in refused
    assert unanswered is not None and "still waiting" in unanswered
    assert "Privacy & Security" not in unanswered
    deadline = Deadline.after(now=10.0, seconds=85.0)
    assert deadline.remaining(10.0) == 85.0
    assert deadline.remaining(90.0) == 5.0
    assert deadline.remaining(200.0) == 0.0


class _Clock:
    """A monotonic clock the test moves by hand; nothing sleeps."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _FakeStore:
    """An EKEventStore double answering synchronously after ``prompt_seconds``."""

    def __init__(
        self,
        clock: _Clock,
        answer: bool | None,
        prompt_seconds: float = 0.0,
        fetch_seconds: float | None = 0.0,
        error: object | None = None,
    ) -> None:
        self._clock = clock
        self._answer = answer
        self._prompt_seconds = prompt_seconds
        self._fetch_seconds = fetch_seconds
        self._error = error

    def _request(self, handler: Callable[[bool, object | None], None]) -> None:
        if self._answer is not None:
            self._clock.now += self._prompt_seconds
            handler(self._answer, self._error)

    def requestFullAccessToEventsWithCompletion_(
        self, handler: Callable[[bool, object | None], None]
    ) -> None:
        self._request(handler)

    def requestFullAccessToRemindersWithCompletion_(
        self, handler: Callable[[bool, object | None], None]
    ) -> None:
        self._request(handler)

    def predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(
        self, start: None, end: None, calendars: None
    ) -> object:
        return object()

    def fetchRemindersMatchingPredicate_completion_(
        self, predicate: object, handler: Callable[[Sequence[object] | None], None]
    ) -> None:
        if self._fetch_seconds is not None:
            self._clock.now += self._fetch_seconds
            handler(())


class _FakeStoreClass:
    def __init__(self, store: _FakeStore) -> None:
        self._store = store

    def alloc(self) -> "_FakeStoreClass":
        return self

    def init(self) -> _FakeStore:
        return self._store


class _FakeEventKit:
    def __init__(self, store: _FakeStore) -> None:
        self.EKEventStore = _FakeStoreClass(store)


def _install_adapter(
    monkeypatch: pytest.MonkeyPatch, store: _FakeStore, clock: _Clock
) -> tuple[list[CalendarKind], list[float]]:
    """Point the adapter at ``store``; record authorization reads and waits.

    The fake event never really waits: an unset wait moves the clock by the
    timeout it was given, as real time passing would.
    """
    reads: list[CalendarKind] = []
    waits: list[float] = []

    def authorization(kind: CalendarKind) -> AuthorizationState:
        reads.append(kind)
        return "not_asked"

    class _FakeEvent:
        def __init__(self) -> None:
            self._set = False

        def set(self) -> None:
            self._set = True

        def wait(self, timeout: float | None = None) -> bool:
            waits.append(timeout or 0.0)
            if not self._set:
                clock.now += timeout or 0.0
            return self._set

    monkeypatch.setattr(calendar_adapter, "authorization", authorization)
    monkeypatch.setattr(calendar_adapter, "_eventkit", lambda: _FakeEventKit(store))
    monkeypatch.setattr(calendar_adapter, "Event", _FakeEvent)
    return reads, waits


def test_unanswered_prompt_is_not_denied_and_authorization_is_read_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 522 (audit D16): on main this said "does not have access" after
    a second authorization read, although the prompt was still waiting."""
    clock = _Clock()
    reads, waits = _install_adapter(monkeypatch, _FakeStore(clock, answer=None), clock)
    calendar = EventKitCalendar(clock=clock)
    with pytest.raises(CalendarAccessError, match="still waiting"):
        calendar.events(datetime(2026, 12, 12, tzinfo=UTC), datetime(2026, 12, 13, tzinfo=UTC))
    assert reads == ["calendar"]
    assert waits == [85.0]


def test_request_access_prompts_only_when_never_asked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 440: setup asks once; a denied grant is left to Settings."""
    clock = _Clock()
    states: list[AuthorizationState] = ["not_asked", "granted", "denied"]

    def fake_authorization(kind: str) -> AuthorizationState:
        return states.pop(0)

    monkeypatch.setattr(calendar_adapter, "authorization", fake_authorization)
    monkeypatch.setattr(
        calendar_adapter, "_eventkit", lambda: _FakeEventKit(_FakeStore(clock, answer=True))
    )
    assert request_access("calendar") == "granted"
    assert request_access("reminders") == "denied"
    assert states == []


def test_request_access_logs_the_native_error_domain_and_code(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 857: EventKit answered at once with no prompt on the owner's
    Mac and the completion's NSError was dropped; log domain and code."""
    clock = _Clock()
    states: list[AuthorizationState] = ["not_asked", "not_asked"]
    error = SimpleNamespace(domain=lambda: "EKErrorDomain", code=lambda: 3)

    def fake_authorization(kind: CalendarKind) -> AuthorizationState:
        return states.pop(0)

    monkeypatch.setattr(calendar_adapter, "authorization", fake_authorization)
    monkeypatch.setattr(
        calendar_adapter,
        "_eventkit",
        lambda: _FakeEventKit(_FakeStore(clock, answer=False, error=error)),
    )
    with caplog.at_level(logging.WARNING, logger="maxd.calendar.adapter"):
        assert request_access("calendar") == "not_asked"
    assert "EKErrorDomain" in caplog.text
    assert "code 3" in caplog.text


def test_refused_prompt_names_the_settings_pane(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock()
    reads, _waits = _install_adapter(
        monkeypatch, _FakeStore(clock, answer=False, prompt_seconds=10.0), clock
    )
    with pytest.raises(CalendarAccessError, match="Privacy & Security → Reminders"):
        EventKitCalendar(clock=clock).reminders()
    assert reads == ["reminders"]


def test_one_deadline_covers_the_prompt_and_the_reminder_fetch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 522 (audit D16): on main the fetch got a fresh 85 seconds after
    the prompt, so one call could block its thread for 170."""
    clock = _Clock()
    _reads, waits = _install_adapter(
        monkeypatch,
        _FakeStore(clock, answer=True, prompt_seconds=80.0, fetch_seconds=4.0),
        clock,
    )
    assert EventKitCalendar(clock=clock).reminders() == ()
    # The double answers synchronously, so each wait records what is left of
    # the one 85-second deadline: 5 after the prompt, 1 after the fetch.
    assert waits == [5.0, 1.0]


def test_a_fetch_that_outlives_the_deadline_times_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _Clock()
    _reads, waits = _install_adapter(
        monkeypatch,
        _FakeStore(clock, answer=True, prompt_seconds=80.0, fetch_seconds=None),
        clock,
    )
    with pytest.raises(CalendarUnavailable, match="timed out"):
        EventKitCalendar(clock=clock).reminders()
    assert waits == [5.0, 5.0]
    assert clock.now == 85.0
