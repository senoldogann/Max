"""Everything that waits on the owner, in one list (task 334).

One real migrated store: a pending approval, an unanswered question and a
run that stopped on a used-up provider window. The list joins only the
store's own rows, so the state that ends a wait is the state the owner's
answer or a new message writes.
"""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from maxd.approvals.types import ApprovalRequest
from maxd.needs_you import NeedsYou, NeedsYouItem, needs_you_count, read_needs_you
from maxd.providers.base import Done, Error
from maxd.rich_items import ITEMS_SCHEMA, QuestionItem, QuestionOption, encode_items
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.db import connect, initialize_database
from support.run_store import finish_run


def _path(tmp_path: Path) -> Path:
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    return path


def _ask(store: ConversationStore, conversation_id: str, question: str) -> str:
    """Store one assistant reply that holds an unanswered question."""
    item = QuestionItem(
        id="call_1",
        type="question",
        question=question,
        options=[
            QuestionOption(id="1", label="One plan"),
            QuestionOption(id="2", label="Another plan"),
        ],
    )
    message = store.add_message(
        conversation_id,
        "assistant",
        question,
        items_json=encode_items([item]),
        items_schema=ITEMS_SCHEMA,
    )
    return message.id


def test_nothing_waits_in_a_new_store(tmp_path: Path) -> None:
    path = _path(tmp_path)
    assert read_needs_you(path) == NeedsYou(count=0, items=())
    assert needs_you_count(path) == 0


def test_a_pending_approval_is_one_row(tmp_path: Path) -> None:
    path = _path(tmp_path)
    chat = ConversationStore(path).create_conversation("Send the report")
    run = RunStore(path).create_run(chat.id)
    opened = ApprovalStore(path).open(
        ApprovalRequest(
            run.id, "fixture_send", "send", "  Send the report\nto Ada ", {}, categories=("send",)
        )
    )
    assert opened is not None
    needs = read_needs_you(path)
    assert needs.count == 1
    assert needs.items == (
        NeedsYouItem(
            id=opened.id,
            kind="approval",
            run_id=run.id,
            conversation_id=chat.id,
            title="Send the report to Ada",
            since=opened.created_at,
        ),
    )


def test_a_long_title_is_cut_flat_to_its_limit(tmp_path: Path) -> None:
    path = _path(tmp_path)
    chat = ConversationStore(path).create_conversation(None)
    run = RunStore(path).create_run(chat.id)
    summary = "Send " + ("a very long message " * 20)
    opened = ApprovalStore(path).open(
        ApprovalRequest(run.id, "fixture_send", "send", summary, {}, categories=("send",))
    )
    assert opened is not None
    title = read_needs_you(path).items[0].title
    assert len(title) == 120
    assert title.endswith("…")
    assert "  " not in title and "\n" not in title


def test_an_unanswered_question_waits_until_the_owner_replies(tmp_path: Path) -> None:
    path = _path(tmp_path)
    store = ConversationStore(path)
    chat = store.create_conversation("Pick a plan")
    message_id = _ask(store, chat.id, "Which plan should I write?")
    item = read_needs_you(path).items[0]
    assert (item.id, item.kind, item.conversation_id, item.title) == (
        message_id,
        "question",
        chat.id,
        "Which plan should I write?",
    )
    store.add_message(chat.id, "user", "The first one")
    assert read_needs_you(path) == NeedsYou(count=0, items=())


def test_a_used_up_window_waits_until_a_new_message(tmp_path: Path) -> None:
    path = _path(tmp_path)
    store = ConversationStore(path)
    runs = RunStore(path)
    chat = store.create_conversation("Summarize the inbox")
    run = runs.create_run(chat.id)
    assert runs.try_end_run(run.id, Error(code="quota", message="The usage window is used up."))
    item = read_needs_you(path).items[0]
    assert (item.id, item.kind, item.run_id, item.conversation_id, item.title) == (
        run.id,
        "blocked",
        run.id,
        chat.id,
        "The usage window is used up.",
    )
    store.add_message(chat.id, "user", "Try again now")
    assert read_needs_you(path).count == 0


def _stamp_run(path: Path, run_id: str, stamp: str) -> None:
    with closing(connect(path)) as db, db:
        db.execute("UPDATE runs SET created_at = ? WHERE id = ?", (stamp, run_id))


def test_a_successful_run_after_a_blocked_one_clears_the_badge(tmp_path: Path) -> None:
    """Task 778: an edit or ask-again starts a fresh run without a new owner
    message; when that run finishes done, the old quota badge must go."""
    path = _path(tmp_path)
    store = ConversationStore(path)
    runs = RunStore(path)
    chat = store.create_conversation("Summarize the inbox")
    owner = store.add_message(chat.id, "user", "first")
    with closing(connect(path)) as db, db:
        db.execute(
            "UPDATE messages SET created_at = ? WHERE id = ?",
            ("2026-01-01T09:00:00+00:00", owner.id),
        )
    blocked = runs.create_run(chat.id)
    assert runs.try_end_run(blocked.id, Error(code="quota", message="The usage window is used up."))
    _stamp_run(path, blocked.id, "2026-01-01T10:00:00+00:00")
    again = runs.create_run(chat.id)
    _stamp_run(path, again.id, "2026-01-01T10:00:05+00:00")
    # In flight: the last finished run is still the blocked one.
    assert [item.id for item in read_needs_you(path).items] == [blocked.id]
    finish_run(runs, again.id, Done())
    assert read_needs_you(path) == NeedsYou(count=0, items=())


def test_a_later_blocked_run_is_the_one_that_waits(tmp_path: Path) -> None:
    path = _path(tmp_path)
    store = ConversationStore(path)
    runs = RunStore(path)
    chat = store.create_conversation("Summarize the inbox")
    old = runs.create_run(chat.id)
    assert runs.try_end_run(old.id, Error(code="quota", message="The window is used up."))
    _stamp_run(path, old.id, "2026-01-01T10:00:00+00:00")
    again = runs.create_run(chat.id)
    _stamp_run(path, again.id, "2026-01-01T10:00:05+00:00")
    finish_run(runs, again.id, Done())
    newest = runs.create_run(chat.id)
    assert runs.try_end_run(newest.id, Error(code="reset", message="Come back later."))
    _stamp_run(path, newest.id, "2026-01-01T10:00:10+00:00")
    [item] = read_needs_you(path).items
    assert (item.id, item.title) == (newest.id, "Come back later.")


def test_a_successful_run_in_another_chat_leaves_this_badge(tmp_path: Path) -> None:
    path = _path(tmp_path)
    store = ConversationStore(path)
    runs = RunStore(path)
    waiting = store.create_conversation("Summarize the inbox")
    blocked = runs.create_run(waiting.id)
    assert runs.try_end_run(blocked.id, Error(code="quota", message="The window is used up."))
    other = store.create_conversation("Other chat")
    success = runs.create_run(other.id)
    finish_run(runs, success.id, Done())
    [item] = read_needs_you(path).items
    assert item.id == blocked.id


def test_another_terminal_error_is_not_a_wait(tmp_path: Path) -> None:
    path = _path(tmp_path)
    chat = ConversationStore(path).create_conversation("Stop here")
    runs = RunStore(path)
    run = runs.create_run(chat.id)
    assert runs.try_end_run(run.id, Error(code="interrupted", message="Stopped."))
    assert read_needs_you(path).count == 0


def test_many_blocked_chats_do_not_open_a_connection_each(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _path(tmp_path)
    conversations = ConversationStore(path)
    runs = RunStore(path)
    for index in range(20):
        chat = conversations.create_conversation(f"Blocked chat {index}")
        run = runs.create_run(chat.id)
        assert runs.try_end_run(run.id, Error(code="quota", message="The usage window is used up."))
    connections = 0
    real_connect = sqlite3.connect

    def counting(*args: object, **kwargs: object) -> sqlite3.Connection:
        nonlocal connections
        connections += 1
        return real_connect(*args, **kwargs)  # type: ignore[arg-type]  # forwards sqlite3.connect's own arguments unchanged

    monkeypatch.setattr(sqlite3, "connect", counting)
    needs = read_needs_you(path)
    assert needs.count == 20
    assert connections <= 4


def test_the_list_is_oldest_first(tmp_path: Path) -> None:
    path = _path(tmp_path)
    store = ConversationStore(path)
    runs = RunStore(path)
    chat = store.create_conversation(None)
    message_id = _ask(store, chat.id, "Which one?")
    run = runs.create_run(chat.id)
    assert runs.try_end_run(run.id, Error(code="reset", message="Come back later."))
    live = runs.create_run(chat.id)
    opened = ApprovalStore(path).open(
        ApprovalRequest(live.id, "fixture_send", "send", "Send it", {}, categories=("send",))
    )
    assert opened is not None
    # Fixed times, so the order is the contract and not the test's wall clock.
    with closing(connect(path)) as db, db:
        db.execute(
            "UPDATE messages SET created_at=? WHERE id=?", ("2026-01-01T10:00:02+00:00", message_id)
        )
        db.execute("UPDATE runs SET created_at=? WHERE id=?", ("2026-01-01T10:00:01+00:00", run.id))
        db.execute(
            "UPDATE approvals SET created_at=? WHERE id=?",
            ("2026-01-01T10:00:03+00:00", opened.id),
        )
    needs = read_needs_you(path)
    assert needs.count == 3
    assert [item.kind for item in needs.items] == ["blocked", "question", "approval"]
    assert [item.since for item in needs.items] == [
        "2026-01-01T10:00:01+00:00",
        "2026-01-01T10:00:02+00:00",
        "2026-01-01T10:00:03+00:00",
    ]
    assert needs_you_count(path) == 3
