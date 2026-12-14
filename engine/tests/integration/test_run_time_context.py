"""Every chat and scheduled run tells the model the owner's local day and time.

A recording provider keeps what each run sends; the stores and the launcher
are the real ones. A chat reads the time in the Mac's zone (``TZ`` here), a
scheduled run in the schedule's own zone, which its cron uses. The day sits
in the system prompt, which stays the same all day so the provider's prompt
cache holds; the hour and minute go into the latest user turn only.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

import pytest

from maxd.api.run_execute import owner_prompt
from maxd.api.run_launch import RUN_LIMITS, RunLauncher
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore

# 13:04 in Tokyo (UTC+09:00) and 23:04 the day before in New York (UTC-05:00).
_NOW = datetime(2026, 12, 11, 4, 4, 30, tzinfo=UTC)


class _RecordingProvider:
    def __init__(self) -> None:
        self.calls: list[tuple[list[ChatMessage], str]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.calls.append((messages, system_prompt))
        yield TextDelta("ok")
        yield Done()


def _desktop_ready() -> None:
    raise AssertionError("these runs do not need the desktop")


def _launcher(settings: Settings, provider: _RecordingProvider) -> RunLauncher:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
    return RunLauncher(
        settings,
        provider,
        _desktop_ready,
        None,
        broker,
        RUN_LIMITS,
        partial(datetime.fromisoformat, _NOW.isoformat()),
        None,
        disabled_keep_awake(),
    )


def test_chat_and_scheduled_runs_carry_their_zones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    settings = Settings(data_dir=tmp_path)
    provider = _RecordingProvider()
    chat = ConversationStore(settings.database_path)

    async def scenario() -> str:
        launcher = _launcher(settings, provider)
        conversation = chat.create_conversation("Time")
        assert launcher.interactive(conversation.id, "What day is it?", None, ()) is not None
        await asyncio.gather(*launcher.tasks)
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(
                prompt="Plan the day",
                kind="cron",
                cron="0 8 * * *",
                timezone="America/New_York",
                approval_mode="full_auto",
            ),
            _NOW - timedelta(days=1),
        )
        launcher.scheduled(DueSlot(schedule, _NOW))
        await asyncio.gather(*launcher.tasks)
        await launcher.close()
        return conversation.id

    conversation_id = asyncio.run(scenario())
    (chat_turns, chat_prompt), (scheduled_turns, scheduled_prompt) = provider.calls
    assert "Today: Friday, 11 December 2026 (2026-12-11)" in chat_prompt
    assert "Time zone: Asia/Tokyo (UTC+09:00)" in chat_prompt
    assert chat_turns[-1].text == "[Current time: 13:04]\nWhat day is it?"
    assert "Today: Thursday, 10 December 2026 (2026-12-10)" in scheduled_prompt
    assert "Time zone: America/New_York (UTC-05:00)" in scheduled_prompt
    assert scheduled_turns[-1].text == (
        "[Current time: 23:04]\n"
        "[This is a scheduled run firing now; do the task, "
        "do not set up a schedule.]\nPlan the day"
    )
    for prompt in (chat_prompt, scheduled_prompt):
        # After the memory section, so the stable part of the prompt comes first.
        assert prompt.index("</memory revision=") < prompt.index("<context>")
        assert prompt.rstrip().endswith("</context>")
        assert "\nLocale: " in prompt
        assert "[Current time" not in prompt.split("<context>")[0]
    # The time reaches the provider, never the stored conversation.
    stored = [message.text for message in chat.list_messages(conversation_id)]
    assert stored == ["What day is it?", "ok"]


def test_two_runs_a_minute_apart_share_one_system_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Europe/Istanbul")
    MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    history = [ChatMessage("user", "What time is it?")]
    zone = partial(str, "Europe/Istanbul")

    def at(moment: datetime) -> tuple[list[ChatMessage], str]:
        clock = partial(datetime.fromisoformat, moment.isoformat())
        prompt = owner_prompt(tmp_path, "claude-subscription", clock, zone, history)
        return prompt.history, prompt.system

    first_turns, first_system = at(_NOW)
    later_turns, later_system = at(_NOW + timedelta(minutes=1))
    assert later_system == first_system
    assert first_turns[-1].text == "[Current time: 07:04]\nWhat time is it?"
    assert later_turns[-1].text == "[Current time: 07:05]\nWhat time is it?"
    assert history == [ChatMessage("user", "What time is it?")]


def test_an_unreadable_zone_fails_the_run_with_its_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TZ", "Mars/Olympus")
    settings = Settings(data_dir=tmp_path)
    provider = _RecordingProvider()

    async def scenario() -> str:
        launcher = _launcher(settings, provider)
        conversation = ConversationStore(settings.database_path).create_conversation("Time")
        run_id = launcher.interactive(conversation.id, "What day is it?", None, ())
        assert run_id is not None
        await asyncio.gather(*launcher.tasks)
        await launcher.close()
        return run_id

    run_id = asyncio.run(scenario())
    assert provider.calls == []
    error = RunStore(settings.database_path).terminal_error(run_id)
    assert error is not None
    assert error.code == "unavailable"
    assert "TZ='Mars/Olympus' is not an IANA time zone name." in error.message
