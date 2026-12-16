"""Calendar and reminder writes through the real gate and policy store (task 441).

The category is System settings (docs/architecture/calendar.md): a Block
refuses without a card and writes nothing, an explicit Ask asks with the
event's own card, and Inherit follows the run's mode. Nothing here touches
EventKit; the adapter is faked at the tool boundary.
"""

import asyncio
from datetime import datetime
from pathlib import Path

from maxd.agent.tools.calendar import CalendarTools
from maxd.agent.tools.registry import JsonObject
from maxd.approvals.types import Approval
from maxd.calendar.logic import (
    CalendarEvent,
    CreatedEvent,
    CreatedReminder,
    EventPlan,
    Reminder,
    ReminderPlan,
)
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS


class _Reader:
    def events(self, start: datetime, end: datetime) -> tuple[CalendarEvent, ...]:
        return ()

    def reminders(self) -> tuple[Reminder, ...]:
        return ()


class _Writer:
    def __init__(self) -> None:
        self.events: list[EventPlan] = []
        self.reminders: list[ReminderPlan] = []

    def create_event(self, plan: EventPlan) -> CreatedEvent:
        self.events.append(plan)
        return CreatedEvent(
            "event-1",
            CalendarEvent(plan.title, plan.start, plan.end, plan.all_day, "Work", plan.location),
        )

    def create_reminder(self, plan: ReminderPlan) -> CreatedReminder:
        self.reminders.append(plan)
        return CreatedReminder("reminder-1", Reminder(plan.title, plan.due, "Inbox"))


def test_a_blocked_calendar_write_refuses_without_a_card(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        writer = _Writer()
        tools = CalendarTools(fixture.gate, _Reader(), writer, lambda run: False).registry()
        fixture.set_policy("system_settings", "block")
        refused = await tools.call(
            fixture.run("full_auto"),
            "calendar_create_event",
            {"title": "Dentist", "start": "2026-12-17T15:00", "calendar": "Work"},
        )
        assert refused.is_error
        assert "Blocked by permissions: system_settings" in refused.text
        assert "Do not retry" in refused.text
        assert writer.events == []
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_an_asked_event_names_the_item_when_and_calendar(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        writer = _Writer()
        tools = CalendarTools(fixture.gate, _Reader(), writer, lambda run: False).registry()
        fixture.set_policy("system_settings", "ask")
        task = asyncio.create_task(
            tools.call(
                fixture.run("full_auto"),
                "calendar_create_event",
                {"title": "Dentist", "start": "2026-12-17T15:00", "calendar": "Work"},
            )
        )
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.category == "system_settings"
        assert pending.categories == ("system_settings",)
        assert pending.title_key == "calendar_create_event"
        assert pending.title_args.control == "Dentist"
        assert [detail.label for detail in pending.details] == ["When", "Calendar", "Category"]
        assert pending.details[0].value.endswith("15:00-16:00")
        assert pending.details[1].value == "Work"
        assert writer.events == []
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        allowed = await task
        assert not allowed.is_error, allowed.text
        assert len(writer.events) == 1

    asyncio.run(scenario())


def test_an_asked_reminder_names_its_due_date_and_the_owner_can_refuse(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        writer = _Writer()
        tools = CalendarTools(fixture.gate, _Reader(), writer, lambda run: False).registry()
        # Inherit under Full Auto allows: no card, the write happens.
        allowed = await tools.call(
            fixture.run("full_auto"), "reminders_create", {"title": "Call the clinic"}
        )
        assert not allowed.is_error, allowed.text
        assert fixture.store.list(["pending"], 10) == []
        assert len(writer.reminders) == 1

        fixture.set_policy("system_settings", "ask")
        task = asyncio.create_task(
            tools.call(
                fixture.run("full_auto"),
                "reminders_create",
                {"title": "Call the clinic", "due": "2026-12-18T09:00", "list": "Health"},
            )
        )
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.title_key == "calendar_create_reminder"
        assert [detail.label for detail in pending.details] == ["When", "List", "Category"]
        assert pending.details[0].value.endswith("09:00")
        assert pending.details[1].value == "Health"
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        denied = await task
        assert denied.is_error and "did not approve" in denied.text
        assert len(writer.reminders) == 1

    asyncio.run(scenario())


async def _one_pending(fixture: PolicyFixture) -> Approval:
    """The single pending card, waited for on the store, not on a clock."""
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [card] = pending
    return card


def test_a_card_shows_the_whole_title_the_full_all_day_range_and_the_location(
    tmp_path: Path,
) -> None:
    """Found by review-429: the card cut a 200-character title at 100, named
    only the first day of a multi-day all-day event, and never showed the
    location the event was added with."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        writer = _Writer()
        tools = CalendarTools(fixture.gate, _Reader(), writer, lambda run: False).registry()
        fixture.set_policy("system_settings", "ask")
        title = "Conference " + "x" * 189
        task = asyncio.create_task(
            tools.call(
                fixture.run("full_auto"),
                "calendar_create_event",
                {
                    "title": title,
                    "start": "2026-12-17",
                    "end": "2026-12-20",
                    "all_day": True,
                    "location": "Messukeskus, Helsinki",
                },
            )
        )
        pending = await _one_pending(fixture)
        assert len(title) == 200
        assert pending.title_args.control == title
        assert [detail.label for detail in pending.details] == ["When", "Location", "Category"]
        assert pending.details[0].value == "2026-12-17 to 2026-12-19 all day"
        assert pending.details[1].value == "Messukeskus, Helsinki"
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert (await task).is_error
        assert writer.events == []

    asyncio.run(scenario())


def test_a_write_in_a_tainted_chat_asks_even_in_full_auto(tmp_path: Path) -> None:
    """Found by review-429 (lead decision): after a chat read untrusted text,
    a calendar or reminder write must ask even in Full Auto, where Inherit
    would otherwise allow it; a Block still refuses it without a card."""

    async def scenario() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        writer = _Writer()
        tools = CalendarTools(fixture.gate, _Reader(), writer, lambda run: True).registry()
        writes: tuple[tuple[str, JsonObject], ...] = (
            ("calendar_create_event", {"title": "Dentist", "start": "2026-12-17T15:00"}),
            ("reminders_create", {"title": "Call the clinic"}),
        )
        for tool, arguments in writes:
            task = asyncio.create_task(tools.call(fixture.run("full_auto"), tool, arguments))
            pending = await _one_pending(fixture)
            assert pending.category == "system_settings"
            assert writer.events == [] and writer.reminders == []
            assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
            assert (await task).is_error
        fixture.set_policy("system_settings", "block")
        refused = await tools.call(
            fixture.run("full_auto"), "reminders_create", {"title": "Call the clinic"}
        )
        assert refused.is_error and "Blocked by permissions" in refused.text
        assert fixture.store.list(["pending"], 10) == []
        assert writer.events == [] and writer.reminders == []

    asyncio.run(scenario())
