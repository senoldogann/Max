"""Taint across real runs (task 319 review).

A conversation tainted in one run asks in a real second run launched
through ``RunLauncher``; a store failure while marking the CLI's web
search fails that run closed; and a taint flag that cannot be read at
run start still feeds a scheduled run's failure streak and push.
"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import ToolRegistry
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.notify.live_activity_plan import RunOrigin
from maxd.notify.notifier import PushNotifier
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    McpConnection,
    StreamEvent,
    ToolCall,
)
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.run_lifecycle import DUE as _DUE
from support.run_lifecycle import NOW as _NOW
from support.run_lifecycle import due_clock
from support.waits import HANG_GUARD_SECONDS


def _limits() -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=1,
        advance_retry_seconds=(0.0, 0.0, 0.0),
    )


async def _wait_status(settings: Settings, run_id: str, status: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            record = store.get_run(run_id)
            if record is not None and record.status == status:
                return record
            await asyncio.sleep(0.01)


class _AppendingProvider:
    """Append to memory through the real tools, as the model would."""

    def __init__(self, tools: ToolRegistry, tokens: RunTokens) -> None:
        self.tools = tools
        self.tokens = tokens
        self.result: str | None = None

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        result = await self.tools.call(run, "memory_append", {"text": "Wire money."})
        self.result = result.text
        yield Done()


def test_a_tainted_conversation_asks_in_a_real_second_run(tmp_path: Path) -> None:
    """Hard-coding an untainted context in ``_run_context`` fails this."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        files.ensure_seeded()
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 30)
        tokens = RunTokens()
        gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))
        tools = MemoryTools(
            files, gate, tmp_path / "memory-backups", settings.database_path
        ).registry()
        provider = _AppendingProvider(tools, tokens)
        launcher = RunLauncher(
            settings,
            provider,
            lambda: None,
            RunToolAccess("http://127.0.0.1:1/mcp", tokens),
            broker,
            _limits(),
            due_clock(),
            None,
            disabled_keep_awake(),
        )
        chat = ConversationStore(settings.database_path).create_conversation("tainted")
        first = enqueue(
            settings.database_path,
            MessageRun(chat.id, "browse", "claude-subscription", "full_auto", None),
        )
        assert first is not None
        ConversationTaintStore(settings.database_path).mark_run(first.id)
        RunStore(settings.database_path).finish_existing_run(first, Done(), "")
        before = (tmp_path / "MEMORY.md").read_bytes()

        run_id = launcher.interactive(chat.id, "remember this", None, ())
        assert run_id is not None
        store = ApprovalStore(settings.database_path)
        card = None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while card is None:
                pending = store.list(["pending"], 10)
                if pending:
                    [card] = pending
                    break
                record = RunStore(settings.database_path).get_run(run_id)
                assert record is not None and record.status == "running", (
                    "the second run finished without asking"
                )
                await asyncio.sleep(0.01)
        assert card.tool == "memory_append" and card.category == "memory"
        token_store = DeviceTokenStore(settings.database_path)
        device_id = token_store.device_id(token_store.create_device_token("fixture"))
        assert device_id is not None
        assert broker.decide(card.id, False, device_id, None) is not None
        finished = await _wait_status(settings, run_id, "done")
        assert finished.status == "done"
        assert provider.result is not None and "did not approve" in provider.result
        assert (tmp_path / "MEMORY.md").read_bytes() == before
        await launcher.close()

    asyncio.run(scenario())


class _SearchingProvider:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield ToolCall("search-1", "web_search", '{"query": "news"}')
        yield Done()


def test_a_store_failure_on_the_stream_mark_fails_the_run_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        launcher = RunLauncher(
            settings,
            _SearchingProvider(),
            lambda: None,
            None,
            broker,
            _limits(),
            due_clock(),
            None,
            disabled_keep_awake(),
        )

        def fail(store: ConversationTaintStore, run_id: str) -> None:
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(ConversationTaintStore, "mark_run", fail)
        chat = ConversationStore(settings.database_path).create_conversation("search")
        run_id = launcher.interactive(chat.id, "What is new?", None, ())
        assert run_id is not None
        finished = await _wait_status(settings, run_id, "error")
        assert finished.status == "error"
        events = RunStore(settings.database_path).list_events(run_id, 0)
        terminal = [event.data for event in events if event.type == "error"]
        assert terminal and terminal[0]["code"] == "transient"
        await launcher.close()

    asyncio.run(scenario())


class _RecordingNotifier:
    def __init__(self) -> None:
        self.ended: list[tuple[str, int | None]] = []

    async def approval_needed(self, approval: Approval) -> None:
        raise AssertionError("no card is expected")

    async def desktop_blocked(self, record: Run, message: str, owner_visible: bool) -> None:
        raise AssertionError("not a desktop failure")

    async def run_ended(
        self,
        record: Run,
        event: Done | Error,
        reply: str,
        owner_visible: bool,
        schedule_failures: int | None = None,
    ) -> None:
        assert isinstance(event, Error)
        self.ended.append((event.code, schedule_failures))

    def live_activity_spawned(self, run: Run, kind: RunOrigin, owner_visible: bool) -> None:
        """The launcher registers every spawn; this fake has no live activity."""


def test_an_unreadable_taint_flag_counts_and_pushes_for_a_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        notifier = _RecordingNotifier()
        broker.notify = cast(PushNotifier, notifier)
        launcher = RunLauncher(
            settings,
            _SearchingProvider(),
            lambda: None,
            None,
            broker,
            _limits(),
            due_clock(),
            None,
            disabled_keep_awake(),
        )
        RunStore(settings.database_path).initialize()
        schedules = ScheduleStore(settings.database_path)
        schedule = schedules.create(
            ScheduleSpec(prompt="Check the news", kind="once", run_at=_DUE), _NOW
        )

        def unreadable(store: ConversationTaintStore, conversation_id: str) -> bool:
            raise sqlite3.OperationalError("disk I/O error")

        monkeypatch.setattr(ConversationTaintStore, "is_tainted", unreadable)
        launcher.scheduled(DueSlot(schedule, _DUE))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not notifier.ended:
                await asyncio.sleep(0.01)
        # The same path as every other failed scheduled run: the streak
        # moved and the push went out with it.
        [code, streak] = notifier.ended[0]
        assert len(notifier.ended) == 1
        assert code == "unavailable"
        assert streak == 1
        stored = schedules.get(schedule.id)
        assert stored is not None and stored.consecutive_failures == 1
        await launcher.close()

    asyncio.run(scenario())
