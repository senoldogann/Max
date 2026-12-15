"""EventKit on a real Mac (task 286).

Skipped unless this process already holds the Calendar and Reminders
grants, naming that reason; on a granted Mac it reads today's events and
the open reminders through the real tools. It never prompts: the grant
check runs first, so a CI runner or an ungranted session skips cleanly.
"""

import asyncio
import sys
from datetime import datetime, timedelta

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.calendar import CalendarTools
from maxd.calendar.adapter import authorization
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
    tools = CalendarTools.on_this_mac(FullAutoGate()).registry()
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
