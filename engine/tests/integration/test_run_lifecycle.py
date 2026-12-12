"""Run lifecycle edges: Stop mid-act, atomic completion, start failure, watchdog.

Task 142 (B4, N3, N4, N10): every allowed gate decision re-checks liveness
per step, the scheduled/private completion commits reply + terminal event +
status in one transaction, a start failure after the run row commits marks
the run error, and a scheduled run that outlives its limit is stopped like a
user Stop with a ``timed_out`` terminal event. Chat runs keep their own limit.
"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import cast

import pytest
from pytest import MonkeyPatch

from maxd.action_identity import ActionIdentity
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import ToolTarget
from maxd.api.run_execute import finish_existing_run
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits, timed_out_message
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.input import Step
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.desktop.service import DesktopService, PreparedControl, Snapshot
from maxd.desktop.view import AxNode
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.recovery import recover_interrupted_runs
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ApprovalMode, ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
_DUE = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)


def _desktop_ready() -> None:
    return None


def _terminal_events(settings: Settings, run_id: str) -> list[dict[str, object]]:
    events = RunStore(settings.database_path).list_events(run_id, 0)
    return [
        cast(dict[str, object], event.data) for event in events if event.type in ("done", "error")
    ]


async def _wait_finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


def _only_run_id(settings: Settings) -> str:
    with connect(settings.database_path) as db:
        rows = db.execute("SELECT id FROM runs ORDER BY rowid").fetchall()
    assert len(rows) == 1
    return cast(str, rows[0][0])


# --- B4: Stop during a multi-step act -------------------------------------


class _Driver:
    """One Save button; the first applied step stops the run, as Stop would."""

    def __init__(self, stop: Callable[[], None]) -> None:
        self.applied: list[str] = []
        self._stop = stop

    def identify(self, app: str | None) -> str:
        return "test.editor"

    def window_key(self, app: str | None) -> int | None:
        return 42

    def read(self, app: str | None) -> Snapshot:
        return Snapshot("test.editor", 2, AxNode("AXButton", 42, title="Save"), False)

    def focus(self, app: str) -> None:
        self.applied.append("focus")

    def restore_focus(self) -> str | None:
        self.applied.append("restore_focus")
        return None

    def prepare(self, snapshot: Snapshot, key: int, step: Step) -> PreparedControl:
        def act() -> None:
            self.applied.append(step.action)
            self._stop()

        return PreparedControl(ActionIdentity("test.editor", "AXButton", "Save", ()), act)


@pytest.mark.parametrize("mode", ["full_auto", "ask_risky"])
def test_stop_during_a_multi_step_act_does_not_run_the_next_step(
    tmp_path: Path, mode: ApprovalMode
) -> None:
    """full_auto and risk-free steps alike re-check liveness per step."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        conversations = ConversationStore(settings.database_path)
        chat = conversations.create_conversation("act")
        assert conversations.update_conversation(chat.id, None, mode) is not None
        record = enqueue(
            settings.database_path, MessageRun(chat.id, "save twice", "scripted", mode, None)
        )
        assert record is not None
        run = RunContext(record.id, mode, None)
        tokens = RunTokens()
        token = tokens.mint(run)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))

        def stop() -> None:
            # What a user Stop leaves behind: token revoked, run terminal.
            tokens.revoke(token)
            RunStore(settings.database_path).try_interrupt_run(record.id, "Stopped by the owner.")

        driver = _Driver(stop)
        service = DesktopService(driver, monotonic)
        try:
            tools = DesktopTools(service, gate).registry()
            assert not (await tools.call(run, "desktop_look", {})).is_error
            result = await tools.call(
                run,
                "desktop_act",
                {"steps": [{"action": "click", "ref": "a1"}, {"action": "click", "ref": "a1"}]},
            )
            assert result.is_error
            assert "This run has ended" in result.text
            assert "Steps completed: 1" in result.text
            # Focus goes back even though the run stopped mid-batch.
            assert driver.applied == ["click", "restore_focus"]
            # A fresh check for the stopped run is refused outright.
            decision = await gate.check(
                run, "desktop_act", ToolTarget("", "click", "AXButton", "Save")
            )
            assert not decision.allowed
        finally:
            await service.close()

    asyncio.run(scenario())


# --- N3/extra: atomic scheduled/private completion -------------------------


def test_finish_existing_run_rolls_back_reply_and_status_on_a_crash_point(
    tmp_path: Path,
) -> None:
    """Failing after the reply insert leaves nothing behind; retry ends once."""
    import logging

    settings = Settings(data_dir=tmp_path)
    conversations = ConversationStore(settings.database_path)
    chat = conversations.create_conversation("scheduled")
    record = enqueue(
        settings.database_path, MessageRun(chat.id, "check", "scripted", "full_auto", None)
    )
    assert record is not None
    with closing(connect(settings.database_path)) as db, db:
        db.execute(
            "CREATE TRIGGER fail_terminal BEFORE INSERT ON run_events"
            " BEGIN SELECT RAISE(ABORT, 'forced crash'); END"
        )
    with pytest.raises(sqlite3.Error):
        finish_existing_run(settings.database_path, record, Done(), "the reply")
    store = RunStore(settings.database_path)
    run = store.get_run(record.id)
    assert run is not None and run.status == "running"
    assert [message.role for message in conversations.list_messages(chat.id)] == ["user"]
    assert store.list_events(record.id, 0) == []

    with closing(connect(settings.database_path)) as db, db:
        db.execute("DROP TRIGGER fail_terminal")
    assert finish_existing_run(settings.database_path, record, Done(), "the reply")
    # A second finish (or recovery) writes nothing: exactly one terminal event.
    assert not finish_existing_run(settings.database_path, record, Done(), "the reply")
    assert recover_interrupted_runs(store, logging.getLogger(__name__)) == 0
    assert _terminal_events(settings, record.id) == [{"type": "done"}]
    replies = [m for m in conversations.list_messages(chat.id) if m.role == "assistant"]
    assert [reply.text for reply in replies] == ["the reply"]
    assert replies[0].run_id == record.id
    finished = store.get_run(record.id)
    assert finished is not None and finished.status == "done"


# --- N4: start failure after the run row commits ---------------------------


class _IdleProvider:
    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        yield Done()


def test_a_failing_history_build_marks_the_scheduled_run_error(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        launcher = RunLauncher(
            settings,
            _IdleProvider(),
            _desktop_ready,
            None,
            broker,
            _limits(60, 60),
            SystemClock().now,
            None,
            disabled_keep_awake(),
        )
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(prompt="Check the inbox", kind="once", run_at=_DUE), _NOW
        )

        def broken_history(self: ConversationStore, conversation_id: str) -> list[object]:
            raise RuntimeError("history unavailable")

        monkeypatch.setattr(ConversationStore, "list_messages", broken_history)
        with pytest.raises(RuntimeError, match="history unavailable"):
            launcher.scheduled(DueSlot(schedule, _DUE))
        run_id = _only_run_id(settings)
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None and run.status == "error" and run.finished_at is not None
        assert _terminal_events(settings, run_id) == [
            {"type": "error", "code": "interrupted", "message": "maxd could not start this run"}
        ]
        await launcher.close()

    asyncio.run(scenario())


# --- N10: scheduled watchdog -----------------------------------------------


class _SlowProvider:
    """Streams one delta, then works for ``delay`` seconds unless cancelled."""

    def __init__(self, tokens: RunTokens, delay: float) -> None:
        self.tokens = tokens
        self.delay = delay
        self.token: str | None = None
        self.cancelled = False
        self.started = asyncio.Event()

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        self.token = mcp.token if mcp is not None else None
        yield TextDelta("working")
        try:
            self.started.set()
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        yield Done()


def _limits(chat: float, scheduled: float) -> RunLimits:
    return RunLimits(
        chat_seconds=chat,
        scheduled_seconds=scheduled,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
    )


def _launcher(
    settings: Settings, provider: _SlowProvider, tokens: RunTokens, limits: RunLimits
) -> RunLauncher:
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    return RunLauncher(
        settings,
        provider,
        _desktop_ready,
        RunToolAccess(
            "http://127.0.0.1:1/mcp",
            tokens,
            web_search=True,
            policy=PolicyStore(settings.database_path),
        ),
        broker,
        limits,
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


#: Room for a slow machine to reach the provider before the limit fires: a
#: scheduled run stores its prompt version first and needs 3 to 30 ms for
#: that on a developer Mac. With 0.05 s a slow first run would be timed out
#: before the provider had started, and the test would then find a provider
#: that was never cancelled.
_SCHEDULED_LIMIT_SECONDS = 1.0


async def _wait_started(provider: _SlowProvider, settings: Settings, run_id: str) -> None:
    """Return once the provider works; fail if the run ended before it got there."""
    runs = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not provider.started.is_set():
            run = runs.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                pytest.fail("the run ended before the provider started working")
            await asyncio.sleep(0.01)


def test_a_scheduled_run_past_the_limit_times_out_like_a_stop(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        tokens = RunTokens()
        provider = _SlowProvider(tokens, 60)
        launcher = _launcher(settings, provider, tokens, _limits(60, _SCHEDULED_LIMIT_SECONDS))
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(prompt="Check the inbox", kind="once", run_at=_DUE), _NOW
        )
        launcher.scheduled(DueSlot(schedule, _DUE))
        run_id = _only_run_id(settings)
        await _wait_started(provider, settings, run_id)
        finished = await _wait_finished(settings, run_id)
        assert finished.status == "error"
        assert _terminal_events(settings, run_id) == [
            {"type": "error", "code": "timed_out", "message": timed_out_message("scheduled")}
        ]
        assert provider.cancelled
        assert provider.token is not None and tokens.resolve(provider.token) is None
        await launcher.close()

    asyncio.run(scenario())


def test_a_chat_run_keeps_its_own_limit_not_the_scheduled_one(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        tokens = RunTokens()
        provider = _SlowProvider(tokens, 0.3)
        launcher = _launcher(settings, provider, tokens, _limits(60, 0.05))
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "hi", None)
        assert run_id is not None
        finished = await _wait_finished(settings, run_id)
        assert finished.status == "done"
        assert _terminal_events(settings, run_id) == [{"type": "done"}]
        await launcher.close()

    asyncio.run(scenario())


#: Room for a slow machine to reach the gate before the limit fires: the run
#: needs 30 to 100 ms for that on a developer Mac. With 0.2 s a loaded runner
#: timed the run out before it had asked, and the test then found no approval
#: at all.
_APPROVAL_WAIT_LIMIT_SECONDS = 2.0


async def _wait_asked(approvals: ApprovalStore, settings: Settings, run_id: str) -> None:
    """Return once the run has asked for its approval; fail if it ended without asking.

    An approval that already expired counts as asked: the limit can fire
    between two looks at the store.
    """
    runs = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not approvals.list(["pending", "expired"], 10):
            run = runs.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                pytest.fail("the run ended before it asked for approval")
            await asyncio.sleep(0.01)


class _AskingProvider:
    """One risky fixture action through the real gate, then done."""

    def __init__(self, gate: ApprovalGate, tokens: RunTokens) -> None:
        self.gate = gate
        self.tokens = tokens

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        await self.gate.check(
            run, "browser_act", ToolTarget("https://mail.example/", "click", "button", "Send reply")
        )
        yield Done()


def test_the_watchdog_counts_approval_waits(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        tokens = RunTokens()
        approvals = ApprovalStore(settings.database_path)
        broker = ApprovalBroker(approvals, 60)
        provider = _AskingProvider(
            ApprovalGate(broker, tokens, PolicyStore(settings.database_path)), tokens
        )
        launcher = RunLauncher(
            settings,
            provider,
            _desktop_ready,
            RunToolAccess(
                "http://127.0.0.1:1/mcp",
                tokens,
                web_search=True,
                policy=PolicyStore(settings.database_path),
            ),
            broker,
            _limits(60, _APPROVAL_WAIT_LIMIT_SECONDS),
            SystemClock().now,
            None,
            disabled_keep_awake(),
        )
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(
                prompt="Check the inbox", kind="once", run_at=_DUE, approval_mode="ask_risky"
            ),
            _NOW,
        )
        launcher.scheduled(DueSlot(schedule, _DUE))
        run_id = _only_run_id(settings)
        # The limit has to fire while the run waits on the owner.
        await _wait_asked(approvals, settings, run_id)
        finished = await _wait_finished(settings, run_id)
        assert finished.status == "error"
        assert _terminal_events(settings, run_id) == [
            {"type": "error", "code": "timed_out", "message": timed_out_message("scheduled")}
        ]
        assert approvals.list(["pending"], 10) == []
        assert len(approvals.list(["expired"], 10)) == 1
        await launcher.close()

    asyncio.run(scenario())
