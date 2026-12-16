"""EventKit on a real Mac (tasks 286 and 441).

Skipped unless this process already holds the Calendar and Reminders
grants, naming that reason; on a granted Mac it reads today's events and
the open reminders through the real tools, then adds one event and one
reminder, reads them back and removes them. It never prompts: the grant
check runs first, so a CI runner or an ungranted session skips cleanly.
"""

import asyncio
import sys
from datetime import datetime, timedelta
from secrets import token_hex

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.calendar import CalendarTools
from maxd.calendar.adapter import EventKitCalendar, authorization
from maxd.calendar.logic import (
    CalendarKind,
    CreatedEvent,
    CreatedReminder,
    EventPlan,
    ReminderPlan,
)
from support.gates import FullAutoGate


def _missing_grant() -> str | None:
    if sys.platform != "darwin":
        return "requires macOS EventKit"
    for kind in ("calendar", "reminders"):
        state = authorization(kind)
        if state != "granted":
            return f"requires the {kind} grant for this process (now {state})"
    return None


pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(_missing_grant() is not None, reason=_missing_grant() or ""),
]


def test_reads_todays_events_and_open_reminders() -> None:
    tools = CalendarTools.on_this_mac(FullAutoGate(), lambda run: False).registry()
    run = RunContext(
        "calendar-mac-test", "full_auto", None, "fixture-chat", ConversationTaint(False)
    )
    today = datetime.now().astimezone().date()
    events = asyncio.run(
        tools.call(
            run,
            "calendar_events",
            {"from": today.isoformat(), "to": (today + timedelta(days=1)).isoformat()},
        )
    )
    assert not events.is_error, events.text
    assert events.text.startswith('<calendar nonce="')
    reminders = asyncio.run(tools.call(run, "reminders_list", {}))
    assert not reminders.is_error, reminders.text
    assert reminders.text.startswith('<calendar nonce="')


class _RecordingWriter:
    """The real adapter, with the saved identifiers kept for cleanup."""

    def __init__(self, inner: EventKitCalendar) -> None:
        self._inner = inner
        self.created: list[tuple[CalendarKind, str]] = []

    def create_event(self, plan: EventPlan) -> CreatedEvent:
        created = self._inner.create_event(plan)
        self.created.append(("calendar", created.identifier))
        return created

    def create_reminder(self, plan: ReminderPlan) -> CreatedReminder:
        created = self._inner.create_reminder(plan)
        self.created.append(("reminders", created.identifier))
        return created


def test_creates_an_event_and_a_reminder_then_removes_them() -> None:
    eventkit = EventKitCalendar()
    writer = _RecordingWriter(eventkit)
    tools = CalendarTools(FullAutoGate(), eventkit, writer, lambda run: False).registry()
    run = RunContext(
        "calendar-mac-write-test", "full_auto", None, "fixture-chat", ConversationTaint(False)
    )
    marker = f"Max integration test {token_hex(4)}"
    start = (datetime.now().astimezone() + timedelta(days=2)).replace(
        hour=15, minute=0, second=0, microsecond=0
    )
    removed: list[bool] = []
    try:
        event = asyncio.run(
            tools.call(run, "calendar_create_event", {"title": marker, "start": start.isoformat()})
        )
        assert not event.is_error, event.text
        assert "Added to Calendar." in event.text and marker in event.text
        assert event.text.startswith('<calendar nonce="')

        reminder = asyncio.run(
            tools.call(
                run,
                "reminders_create",
                {"title": marker, "due": (start + timedelta(hours=1)).isoformat()},
            )
        )
        assert not reminder.is_error, reminder.text
        assert "Added to Reminders." in reminder.text and marker in reminder.text
        assert reminder.text.startswith('<calendar nonce="')

        found = asyncio.run(
            tools.call(
                run,
                "calendar_events",
                {
                    "from": start.date().isoformat(),
                    "to": (start + timedelta(days=1)).date().isoformat(),
                },
            )
        )
        assert not found.is_error, found.text
        assert marker in found.text
        assert len(writer.created) == 2
    finally:
        removed = [eventkit.remove(kind, identifier) for kind, identifier in writer.created]
    assert removed == [True, True]
