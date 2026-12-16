"""Instant admission plumbing (task 691, slice a): the owner-chat
branch decides on the run's own stored message and puts the intent
on the plan; nothing executes it yet.
"""

from contextlib import closing
from pathlib import Path

import pytest

from maxd.agent.instant.admission import MessageSource
from maxd.agent.instant.grammar import InstantIntent
from maxd.agent.run_tokens import RunTokens
from maxd.api.run_execute import RunPlan
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.reply_to import ReplyTarget
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.chat_queue import MessageIDConflict, accept_chat_message, accept_new_chat


def _launcher(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[RunLauncher, list[InstantIntent | None]]:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    plans: list[InstantIntent | None] = []

    def spawn(_self: RunLauncher, _run: Run, plan: RunPlan, *_rest: object) -> None:
        plans.append(plan.instant)

    monkeypatch.setattr(RunLauncher, "_spawn", spawn)
    launcher = RunLauncher(
        settings, None, lambda: None, RunToolAccess("http://127.0.0.1:1/mcp", RunTokens()),
        ApprovalBroker(ApprovalStore(settings.database_path), 60), RUN_LIMITS,
        SystemClock().now, None, disabled_keep_awake(),
    )  # fmt: skip
    return launcher, plans


def test_the_owner_branch_admits_only_the_owners_own_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher, plans = _launcher(tmp_path, monkeypatch)
    store = ConversationStore(launcher.settings.database_path)
    admitted = InstantIntent("open", "Safari", None, None)
    cases: list[tuple[MessageSource | None, InstantIntent | None]] = [
        ("composer", admitted), ("dictation", admitted), ("voice", None),
        ("intent", None), ("share", None), (None, None),
    ]  # fmt: skip
    for source, _expected in cases:
        chat = store.create_conversation("chat")
        assert launcher.interactive(chat.id, "open Safari", None, (), source=source)
    # An ask_owner tap: the owner's words, but answering a question.
    chat = store.create_conversation("chat")
    asked = store.add_message(chat.id, "assistant", "Shall I open Safari?")
    assert launcher.interactive(
        chat.id, "open Safari", None, (), reply_to=ReplyTarget(asked.id), source="composer"
    )
    assert plans == [expected for _source, expected in cases] + [None]


def test_an_accepted_idea_is_never_admitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    launcher, plans = _launcher(tmp_path, monkeypatch)
    path = launcher.settings.database_path
    chat_id, _run_id = accept_new_chat(path, "Open Safari", "open Safari", "claude-subscription")
    # Even a row claiming the composer cannot outvote origin='idea'.
    with closing(connect(path)) as db, db:
        db.execute("UPDATE messages SET source = 'composer' WHERE conversation_id = ?", (chat_id,))
    launcher.resume_queue()
    assert plans == [None]


def test_a_replayed_send_must_keep_its_source(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    RunStore(settings.database_path).initialize()
    chat = ConversationStore(settings.database_path).create_conversation("chat")

    def send(source: MessageSource) -> str | None:
        return accept_chat_message(
            settings.database_path, chat.id, "open Safari", "fake", "a" * 32, source=source
        )

    run_id = send("composer")
    assert run_id is not None and send("composer") == run_id
    with pytest.raises(MessageIDConflict):
        send("voice")
