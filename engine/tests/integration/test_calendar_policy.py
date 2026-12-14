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
from maxd.calendar.logic import (
    CalendarEvent,
    CreatedEvent,
    CreatedReminder,
    EventPlan,
    Reminder,
    ReminderPlan,
)
from support.policy_fixture import PolicyFixture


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
        tools = CalendarTools(fixture.gate, _Reader(), writer).registry()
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
        tools = CalendarTools(fixture.gate, _Reader(), writer).registry()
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
        tools = CalendarTools(fixture.gate, _Reader(), writer).registry()
        # Inherit under Full Auto allows: no card, the write happens.
        allowed = await tools.call(
            fixture.run("full_auto"), "reminders_create", {"title": "Buy milk"}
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
