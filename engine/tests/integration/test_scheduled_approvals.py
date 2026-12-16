"""Scheduled ask_risky runs wait for the owner like interactive ones do.

A fake provider calls the real ApprovalGate from one fixture tool, and a real
SQLite store records the run, its events and its approvals. Nothing here
sleeps for the approval ceiling except the short timeout test.
"""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.activity import RESTARTED_TITLE, WAITING_PREFIX, ActivityItem
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api.app import create_app
from maxd.api.auth import API_VERSION
from maxd.api.run_launch import (
    RUN_LIMITS,
    STOPPED_MESSAGE,
    RunLauncher,
    RunToolAccess,
)
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval, ApprovalRequest
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, Run, RunStore, connect
from maxd.store.activity import ActivityStore
from maxd.store.approvals import ApprovalStore
from maxd.store.chat_queue import claim_next_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.run_lifecycle import DUE as _DUE
from support.run_lifecycle import NOW as _NOW
from support.run_lifecycle import due_clock
from support.run_store import finish_run
from support.waits import HANG_GUARD_SECONDS


class _FakeProvider:
    """One risky fixture action per run, asked through the real gate."""

    def __init__(self, gate: ApprovalGate, tokens: RunTokens) -> None:
        self.gate = gate
        self.tokens = tokens
        self.started = asyncio.Event()
        self.results: asyncio.Queue[ToolResult] = asyncio.Queue()
        self.effects: list[str] = []
        self.registry = ToolRegistry(
            ((ToolSpec("fixture_send", "Fixture action.", {"type": "object"}), self._tool),)
        )

    async def _tool(self, run: RunContext, args: JsonObject) -> ToolResult:
        label = str(args["name"])
        decision = await self.gate.check(
            run, "browser_act", ToolTarget("https://mail.example/", "click", "button", label)
        )
        if reason := decision.refusal("The action was not allowed."):
            return ToolResult(reason, True)
        self.effects.append(label)
        return ToolResult("sent in fixture", False)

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
        self.started.set()
        result = await self.registry.call(run, "fixture_send", {"name": "Send reply"})
        await self.results.put(result)
        yield TextDelta(result.text)
        yield Done()


def _desktop_ready() -> None:
    return None


@dataclass(frozen=True, slots=True)
class _Scheduled:
    settings: Settings
    launcher: RunLauncher
    broker: ApprovalBroker
    provider: _FakeProvider
    approvals: ApprovalStore
    device_id: int
    run_id: str


def _run_ids(settings: Settings) -> list[str]:
    with connect(settings.database_path) as db:
        return [cast(str, row[0]) for row in db.execute("SELECT id FROM runs ORDER BY rowid")]


def _seed_scheduled_run(settings: Settings, prompt: str = "Check the inbox") -> str:
    """Store a due ask_risky schedule, its run and its prompt without a task."""
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt=prompt, kind="once", run_at=_DUE, approval_mode="ask_risky"),
        _NOW,
    )
    record = enqueue(
        settings.database_path,
        MessageRun(
            None,
            schedule.prompt,
            schedule.provider,
            schedule.approval_mode,
            DueSlot(schedule, _DUE),
        ),
    )
    assert record is not None
    # Stored queued in its home chat (task 566); claim it so the run
    # is running, as a claimed scheduled run is.
    claimed = claim_next_chat_message(settings.database_path, record.require_conversation_id())
    assert claimed is not None and claimed.id == record.id
    return record.id


@asynccontextmanager
async def _scheduled_run(settings: Settings, timeout: float) -> AsyncGenerator[_Scheduled]:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    approvals = ApprovalStore(settings.database_path)
    broker = ApprovalBroker(approvals, timeout)
    tokens = RunTokens()
    provider = _FakeProvider(
        ApprovalGate(broker, tokens, PolicyStore(settings.database_path)), tokens
    )
    launcher = RunLauncher(
        settings,
        provider,
        _desktop_ready,
        RunToolAccess(
            "http://127.0.0.1:1/mcp",
            tokens,
        ),
        broker,
        RUN_LIMITS,
        due_clock(),
        None,
        disabled_keep_awake(),
    )
    device_store = DeviceTokenStore(settings.database_path)
    device_id = device_store.device_id(device_store.create_device_token("fixture phone"))
    assert device_id is not None
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Check the inbox", kind="once", run_at=_DUE, approval_mode="ask_risky"),
        _NOW,
    )
    launcher.scheduled(DueSlot(schedule, _DUE))
    [run_id] = _run_ids(settings)
    try:
        yield _Scheduled(settings, launcher, broker, provider, approvals, device_id, run_id)
    finally:
        await launcher.close()


async def _wait_started(provider: _FakeProvider) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await provider.started.wait()


async def _result(provider: _FakeProvider) -> ToolResult:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        return await provider.results.get()


async def _wait_pending(approvals: ApprovalStore, run_id: str) -> Approval:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            for approval in approvals.list(["pending"], 10):
                if approval.run_id == run_id:
                    return approval
            await asyncio.sleep(0.01)


async def _wait_finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


def _waiting_row(settings: Settings, run_id: str) -> ActivityItem:
    items = [
        item for item in ActivityStore(settings.database_path).list_items(10) if item.id == run_id
    ]
    assert len(items) == 1
    return items[0]


def _event_types(settings: Settings, run_id: str) -> list[str]:
    return [event.type for event in RunStore(settings.database_path).list_events(run_id, 0)]


def test_a_scheduled_run_waits_then_runs_the_approved_action(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _scheduled_run(Settings(data_dir=tmp_path), 3) as scheduled:
            await _wait_started(scheduled.provider)
            pending = await _wait_pending(scheduled.approvals, scheduled.run_id)
            assert pending.category == "send"

            run = RunStore(scheduled.settings.database_path).get_run(scheduled.run_id)
            assert run is not None
            assert run.status == "running" and run.schedule_id is not None
            assert run.approval_mode == "ask_risky"
            assert scheduled.provider.effects == [] and scheduled.provider.results.empty()

            waiting = _waiting_row(scheduled.settings, scheduled.run_id)
            assert (waiting.kind, waiting.icon) == ("scheduled", "clock")
            assert waiting.title == "Check the inbox"
            assert waiting.detail.startswith(WAITING_PREFIX)
            assert "Send reply" in waiting.detail
            assert waiting.state == "waiting"
            assert (
                waiting.approval_summary
                == 'Send: "click", host "mail.example", role "button", name "Send reply"'
            )
            assert waiting.approval_id == pending.id

            decided = scheduled.broker.decide(pending.id, True, scheduled.device_id, None)
            assert decided is not None and decided.status == "allowed"

            result = await _result(scheduled.provider)
            assert not result.is_error
            assert scheduled.provider.effects == ["Send reply"]
            finished = await _wait_finished(scheduled.settings, scheduled.run_id)
            assert finished.status == "done"
            assert scheduled.approvals.list(["pending"], 10) == []
            assert len(scheduled.approvals.list(["allowed"], 10)) == 1
            # The stream carries the same approval events a chat run does,
            # plus the approval wait's own tool step (task 548).
            assert _event_types(scheduled.settings, scheduled.run_id) == [
                "approval_requested",
                "approval_resolved",
                "tool_step",
                "text_delta",
                "done",
            ]
            # One row per run: the wait becomes the finish row, not a second one.
            finished_row = _waiting_row(scheduled.settings, scheduled.run_id)
            assert finished_row.kind == "scheduled"
            assert finished_row.title == "Check the inbox"
            assert finished_row.detail == ""
            assert finished_row.approval_id is None
            assert finished_row.state == "finished"
            assert finished_row.approval_summary is None

    asyncio.run(scenario())


def test_a_denied_scheduled_approval_stops_the_run_without_the_action(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _scheduled_run(Settings(data_dir=tmp_path), 3) as scheduled:
            await _wait_started(scheduled.provider)
            pending = await _wait_pending(scheduled.approvals, scheduled.run_id)
            decided = scheduled.broker.decide(pending.id, False, scheduled.device_id, None)
            assert decided is not None and decided.status == "denied"

            result = await _result(scheduled.provider)
            assert result.is_error
            assert "Do not retry" in result.text
            assert scheduled.provider.effects == []
            finished = await _wait_finished(scheduled.settings, scheduled.run_id)
            assert finished.status == "done"
            assert scheduled.approvals.list(["pending"], 10) == []
            assert len(scheduled.approvals.list(["denied"], 10)) == 1

    asyncio.run(scenario())


def test_an_unanswered_scheduled_approval_expires(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _scheduled_run(Settings(data_dir=tmp_path), 0.02) as scheduled:
            result = await _result(scheduled.provider)
            assert result.is_error and scheduled.provider.effects == []
            [expired] = scheduled.approvals.list(["expired"], 10)
            assert scheduled.approvals.list(["pending"], 10) == []
            finished = await _wait_finished(scheduled.settings, scheduled.run_id)
            assert finished.status == "done"
            assert _event_types(scheduled.settings, scheduled.run_id)[1] == "approval_resolved"
            assert expired.decided_at is not None

    asyncio.run(scenario())


def test_stopping_a_scheduled_run_expires_and_ends_it(tmp_path: Path) -> None:
    async def scenario() -> None:
        async with _scheduled_run(Settings(data_dir=tmp_path), 3) as scheduled:
            await _wait_started(scheduled.provider)
            pending = await _wait_pending(scheduled.approvals, scheduled.run_id)
            assert await scheduled.launcher.stop(scheduled.run_id, reason="owner") == "stopped"

            assert scheduled.provider.results.empty()
            assert scheduled.approvals.list(["pending"], 10) == []
            [expired] = scheduled.approvals.list(["expired"], 10)
            assert expired.id == pending.id
            run = RunStore(scheduled.settings.database_path).get_run(scheduled.run_id)
            assert run is not None and run.status == "error"
            terminal = RunStore(scheduled.settings.database_path).terminal_error(scheduled.run_id)
            assert terminal is not None and terminal.message == STOPPED_MESSAGE
            row = _waiting_row(scheduled.settings, scheduled.run_id)
            assert row.kind == "interrupted"
            assert row.title == "Check the inbox"
            assert row.detail == STOPPED_MESSAGE

    asyncio.run(scenario())


def test_a_restart_ends_the_run_and_clears_the_pending_approval(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    create_app(settings, None)
    run_id = _seed_scheduled_run(settings, prompt="Her sabah gelen kutusunu kontrol et")
    approvals = ApprovalStore(settings.database_path)
    pending = approvals.open(
        ApprovalRequest(
            run_id,
            "browser_act",
            "send",
            "Send: Send reply",
            {},
            categories=("web_browsing", "send"),
        )
    )
    assert pending is not None

    # The next start recovers the in-flight run before it serves anything.
    create_app(settings, None)
    assert approvals.list(["pending"], 10) == []
    [expired] = approvals.list(["expired"], 10)
    assert expired.id == pending.id
    store = RunStore(settings.database_path)
    run = store.get_run(run_id)
    assert run is not None and run.status == "error"
    assert [event.type for event in store.list_events(run_id, 0)] == [
        "approval_requested",
        "approval_resolved",
        "error",
    ]
    [row] = ActivityStore(settings.database_path).list_items(10)
    assert row.id == run_id
    assert row.kind == "interrupted"
    assert row.title == RESTARTED_TITLE
    assert row.detail == "Her sabah gelen kutusunu kontrol et"


def test_the_activity_api_shows_one_row_while_a_scheduled_run_waits(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture phone")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    client = cast(httpx.Client, TestClient(app, headers=headers))
    # Seed before the lifespan starts the scheduler: its first tick can land
    # after the schedule row exists but before the seed claims the slot, and
    # the past-due one-off then launches for real, so the seed's enqueue
    # returns None. Seeded first, the slot is already spent when the
    # scheduler ticks, and the pending approval is stored before any read.
    run_id = _seed_scheduled_run(settings)
    approvals = ApprovalStore(settings.database_path)
    pending = approvals.open(
        ApprovalRequest(
            run_id,
            "browser_act",
            "send",
            "Send: Send reply",
            {},
            categories=("web_browsing", "send"),
        )
    )
    assert pending is not None
    with client:
        response = client.get("/v1/activity", params={"limit": 10})
        assert response.status_code == 200
        items = cast(list[JsonObject], response.json())
        [item] = items
        assert item["id"] == run_id
        assert item["kind"] == "scheduled" and item["icon"] == "clock"
        assert item["title"] == "Check the inbox"
        assert str(item["detail"]).startswith(WAITING_PREFIX)
        assert item["state"] == "waiting"
        assert item["approval_summary"] == "Send: Send reply"
        assert item["approval_id"] == pending.id

        # Once it ends, the same row carries the outcome; the wait is not a second row.
        approvals.expire(pending.id)
        finish_run(RunStore(settings.database_path), run_id, Done())
        response = client.get("/v1/activity", params={"limit": 10})
        assert response.status_code == 200
        [item] = cast(list[JsonObject], response.json())
        assert item["id"] == run_id
        assert item["kind"] == "scheduled"
        assert item["detail"] == ""
        assert item["state"] == "finished"
        assert item["approval_summary"] is None
        assert item["approval_id"] is None
