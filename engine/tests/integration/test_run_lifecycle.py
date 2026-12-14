"""Run lifecycle edges: Stop mid-act, atomic completion, start failure, watchdog.

Task 142 (B4, N3, N4, N10): every allowed gate decision re-checks liveness
per step, the scheduled/private completion commits reply + terminal event +
status in one transaction, a start failure after the run row commits marks
the run error, and a scheduled run that outlives its limit is stopped like a
user Stop with a ``timed_out`` terminal event. Chat runs keep their own limit.
"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing
from pathlib import Path
from time import monotonic

import pytest
from pytest import MonkeyPatch

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import ToolTarget
from maxd.api.run_execute import finish_existing_run
from maxd.api.run_launch import RunLauncher
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.desktop.service import DesktopService
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.recovery import recover_interrupted_runs
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ApprovalMode, ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.queue_errors import BrokenHistoryReads
from support.run_lifecycle import DUE as _DUE
from support.run_lifecycle import NOW as _NOW
from support.run_lifecycle import desktop_ready as _desktop_ready
from support.run_lifecycle import limits as _limits
from support.run_lifecycle import terminal_events as _terminal_events
from support.stopping_driver import StoppingDriver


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
        run = RunContext(
            record.id,
            mode,
            None,
            record.conversation_id,
            ConversationTaint(False),
            start_rule=record.start_rule,
        )
        tokens = RunTokens()
        token = tokens.mint(run)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        gate = ApprovalGate(broker, tokens, PolicyStore(settings.database_path))

        def stop() -> None:
            # What a user Stop leaves behind: token revoked, run terminal.
            tokens.revoke(token)
            RunStore(settings.database_path).try_interrupt_run(record.id, "Stopped by the owner.")

        driver = StoppingDriver(stop)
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
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield Done()


def test_a_failing_history_build_marks_the_scheduled_run_error(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """PR #428 review N2: two failed starts must not keep their
    scheduled-concurrency places. Both history reads fail, both runs
    end in error, and once reads recover a third schedule still gets
    its run row and starts, queue resume included."""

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
        schedules = [
            ScheduleStore(settings.database_path).create(
                ScheduleSpec(prompt=f"Check {name}", kind="once", run_at=_DUE), _NOW
            )
            for name in ("one", "two", "three")
        ]
        history = BrokenHistoryReads(monkeypatch, failures=2)
        # Each slot is stored queued and claimed through the chat
        # queue (task 566), so a failed claim ends the run through
        # the queue's failed-start path instead of raising here; the
        # slot stays consumed. The concurrency limit is two, so the
        # third offer is where a leaked place would strand it.
        for schedule in schedules:
            launcher.scheduled(DueSlot(schedule, _DUE))
        assert history.calls == 3
        launcher.resume_queue()
        await asyncio.gather(*launcher.tasks)
        with connect(settings.database_path) as db:
            run_ids = [row[0] for row in db.execute("SELECT id FROM runs ORDER BY rowid")]
        assert len(run_ids) == 3
        runs = [RunStore(settings.database_path).get_run(run_id) for run_id in run_ids]
        assert [run.status if run is not None else None for run in runs] == [
            "error",
            "error",
            "done",
        ]
        for run in runs[:2]:
            assert run is not None and run.finished_at is not None
            assert _terminal_events(settings, run.id) == [
                {"type": "error", "code": "interrupted", "message": "maxd could not start this run"}
            ]
        await launcher.close()

    asyncio.run(scenario())
