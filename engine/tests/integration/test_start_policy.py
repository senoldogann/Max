"""Task 386: the launcher's liveness read is not a second admission."""

import asyncio
import logging
import sqlite3
from contextlib import closing
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.approvals.broker import ApprovalBroker
from maxd.recovery import recover_interrupted_runs
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import ConversationStore, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.chat_queue import (
    accept_chat_message,
    admit_chat_message,
    claim_next_chat_message,
    return_unstarted,
)
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import claim_manual_resume
from maxd.store.run_wake import notify_run_changed
from support.progress_fixture import make_launcher, make_settings
from support.run_lifecycle import DUE, NOW, wait_finished
from support.run_stop import HeldProvider


class _Contexts(RunTokens):
    def __init__(self) -> None:
        super().__init__()
        self.started: list[RunContext] = []

    def mint(self, run: RunContext) -> str:
        self.started.append(run)
        return super().mint(run)


@pytest.mark.parametrize("missing", [False, True])
def test_claim_origin_survives_liveness_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: bool
) -> None:
    """Task 386: a later read must neither replace nor repair the original policy."""
    settings = make_settings(tmp_path)
    path = settings.database_path
    chats = ConversationStore(path)
    chat = chats.create_conversation("Test").id
    policy = PolicyStore(path)
    initial = policy.read()
    if missing:
        with closing(connect(path)) as db, db:
            db.execute("CREATE TABLE saved_policy AS SELECT * FROM permission_policy")
            db.execute("DELETE FROM permission_policy")
    contexts = _Contexts()
    provider = HeldProvider(set(), False, False)

    def after_commit(db_path: Path, run_id: str) -> None:
        row = RunStore(db_path).get_run(run_id)
        if row is not None and row.status == "running":
            if missing:
                with closing(connect(path)) as db, db:
                    db.execute("INSERT INTO permission_policy SELECT * FROM saved_policy")
            policy.patch("send", "block", initial.revision)
        notify_run_changed(db_path, run_id)

    async def scenario() -> None:
        broker = ApprovalBroker(ApprovalStore(path), 60)
        launcher = make_launcher(settings, provider, contexts, broker)
        try:
            monkeypatch.setattr("maxd.store.chat_queue.notify_run_changed", after_commit)
            run_id = await launcher.submit_message(
                chat,
                lambda: admit_chat_message(path, chat, "Hello", settings.provider, None),
                release_replay=False,
            )
            assert run_id is not None
            result = await wait_finished(settings, run_id)
            assert policy.read().choice_for("send") == "block"
            if missing:
                assert result.status == "error" and not contexts.started and not provider.prompts
            else:
                assert result.status == "done"
                [run] = contexts.started
                assert run.start_policy is not None and run.start_policy.policy == initial
                assert not contexts.is_live(run)
        finally:
            await launcher.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["feed", "hook", "job"])
def test_immediate_admission_inside_insert(
    tmp_path: Path, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 386: no worker may read a new baseline after the RUNNING insert."""
    path = make_settings(tmp_path).database_path
    message = MessageRun(None, "Hello", "claude-subscription", "ask_risky", None)
    if kind == "hook":
        spec = ScheduleSpec(prompt="Hello", kind="once", run_at=DUE, approval_mode="full_auto")
        message = replace(message, hook_schedule=ScheduleStore(path).create(spec, NOW))
    elif kind == "feed":
        message = replace(message, feed=True)
    else:
        message = replace(
            message, conversation_id=ConversationStore(path).create_conversation("Test").id
        )
    trace: list[str] = []

    def traced(location: Path) -> sqlite3.Connection:
        db = connect(location)
        db.set_trace_callback(trace.append)
        return db

    monkeypatch.setattr("maxd.store.run_queue.connect", traced)
    run = enqueue(path, message)
    assert run is not None and run.status == "running"
    origin = run.start_policy
    assert origin is not None and origin.policy == PolicyStore(path).read()
    assert origin.mode == origin.conversation_mode == run.approval_mode
    assert origin.schedule_mode == ("full_auto" if kind == "hook" else None)
    [capture] = [i for i, sql in enumerate(trace) if "permission_policy" in sql]
    assert trace.index("BEGIN IMMEDIATE") < capture < trace.index("COMMIT")
    assert "start_policy" not in repr(run)
    for key in ("mode", "conversation_mode"):
        with pytest.raises(FrozenInstanceError):
            setattr(origin, key, "invalid")


def test_admission_captures_the_stored_never_ask_flag(tmp_path: Path) -> None:
    """Task 386: the admission query must supply task 830's full policy row."""
    path = make_settings(tmp_path).database_path
    policy = PolicyStore(path)
    policy.initialize()
    with closing(connect(path)) as db, db:
        db.execute("UPDATE permission_policy SET never_ask = 1 WHERE id = 1")
    chat = ConversationStore(path).create_conversation("Test").id
    run = enqueue(path, MessageRun(chat, "Hello", "claude-subscription", "ask_risky", None))
    assert run is not None and run.start_policy is not None
    assert run.start_policy.policy == policy.read()
    assert run.start_policy.policy.never_ask


def test_scheduled_claim_takes_current_origin_not_enqueue_time(tmp_path: Path) -> None:
    """Task 386: queue waiting and a returned claim confer no starting policy."""
    path = make_settings(tmp_path).database_path
    chats = ConversationStore(path)
    chat = chats.create_conversation("Test").id
    spec = ScheduleSpec(prompt="Hello", kind="once", run_at=DUE, approval_mode="full_auto")
    schedule = ScheduleStore(path).create_from_chat(spec, NOW, chat)
    message = MessageRun(None, "Hello", schedule.provider, "full_auto", DueSlot(schedule, DUE))
    queued = enqueue(path, message)
    assert queued is not None and queued.start_policy is None
    chats.update_conversation(chat, None, "ask_risky")
    policy = PolicyStore(path)
    at_claim = policy.patch("memory", "ask", policy.read().revision)
    first = claim_next_chat_message(path, chat)
    assert first is not None and first.start_policy is not None
    assert first.start_policy.policy == at_claim
    assert first.start_policy.mode == first.start_policy.schedule_mode == "full_auto"
    assert first.start_policy.conversation_mode == "ask_risky"
    return_unstarted(path, first.id)
    later = policy.patch("memory", "block", at_claim.revision)
    second = claim_next_chat_message(path, chat)
    assert second is not None and second.start_policy is not None and second.id == first.id
    assert second.start_policy.policy == later and first.start_policy.policy == at_claim


def test_recovery_interrupts_started_runs_and_resume_claims_afresh(tmp_path: Path) -> None:
    """Task 386: restart cannot restore an active run from a row without an origin."""
    path = make_settings(tmp_path).database_path
    runs = RunStore(path)
    chat = ConversationStore(path).create_conversation("Test").id
    provider = "claude-subscription"
    original = accept_chat_message(path, chat, "Hello", provider, None)
    first = claim_next_chat_message(path, chat)
    assert first is not None and first.id == original
    feed = enqueue(path, MessageRun(None, "News", provider, "ask_risky", None, feed=True))
    assert feed is not None
    other = ConversationStore(path).create_conversation("Waiting").id
    waiting = accept_chat_message(path, other, "Queued", provider, None)
    for record in (first, feed):
        stored = runs.get_run(record.id)
        assert stored is not None and stored.start_policy is None
        assert record.start_policy is not None
    assert recover_interrupted_runs(runs, logging.getLogger(__name__)) == 2
    assert [(r.id, r.status) for r in runs.list_in_flight()] == [(waiting, "queued")]
    resumed = claim_manual_resume(path, first.id, "Continue.", provider)
    assert resumed is not None and resumed != original
    policy = PolicyStore(path)
    current = policy.patch("delete", "block", policy.read().revision)
    for conversation, expected in ((chat, resumed), (other, waiting)):
        claimed = claim_next_chat_message(path, conversation)
        assert claimed is not None and claimed.id == expected and claimed.start_policy is not None
        assert claimed.start_policy.policy == current
