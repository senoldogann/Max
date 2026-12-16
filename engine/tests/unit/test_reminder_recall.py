"""A reminder that fires in an owner chat never hides that chat (task 774).

Found by dot's audit of main d7a237a5 (task 774): once a one-off reminder
fired in its owner chat, the whole chat left memory recall and its
unanswered question stopped waiting, even after the schedule was deleted
and the owner wrote again. The rows below are the ones ``enqueue`` and a
finished scheduled run store: a ``scheduled`` run with a schedule id, its
``scheduled_event`` user turn and the reply linked to that run.
"""

import asyncio
import sqlite3
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.recall import RecallTools
from maxd.needs_you import read_needs_you
from maxd.rich_items import ITEMS_SCHEMA, QuestionItem, QuestionOption, encode_items
from maxd.store import ConversationStore, initialize_database
from maxd.store.conversation_text import search_keys
from support.gates import FullAutoGate

_RUN = RunContext("current-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
_QUESTION = encode_items(
    [
        QuestionItem(
            id="call_1",
            type="question",
            question="Which plan?",
            options=[QuestionOption(id="1", label="One"), QuestionOption(id="2", label="Two")],
        )
    ]
)


def _message(
    db: sqlite3.Connection,
    chat: str,
    role: str,
    text: str,
    at: str,
    *,
    run_id: str | None = None,
    kind: str | None = None,
    items: str | None = None,
) -> None:
    folded, turkish = search_keys(text)
    db.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id, kind,"
        " items_json, items_schema, search_text, search_text_tr)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            f"m-{at}",
            chat,
            role,
            text,
            f"2026-12-01T00:00:{at}+00:00",
            run_id,
            kind,
            items,
            ITEMS_SCHEMA if items else None,
            folded,
            turkish,
        ),
    )


def _run(db: sqlite3.Connection, chat: str, run_id: str, schedule_id: str | None) -> None:
    db.execute(
        "INSERT INTO runs (id, conversation_id, status, created_at, schedule_id, prompt_version,"
        " kind) VALUES (?, ?, 'finished', '2026-12-01T00:00:00+00:00', ?, 3, ?)",
        (run_id, chat, schedule_id, "scheduled" if schedule_id else "chat"),
    )


def _owner_chat(path: Path) -> str:
    """An owner chat: a genuine turn, then a question still waiting."""
    chat = ConversationStore(path).create_conversation("Garden").id
    with sqlite3.connect(path) as db:
        _run(db, chat, "run-owner", None)
        _message(db, chat, "user", "Plan the tomato beds", "01")
        _message(db, chat, "assistant", "Which plan?", "02", run_id="run-owner", items=_QUESTION)
    return chat


def _fire(path: Path, chat: str) -> None:
    """The reminder's run, event turn and linked reply, as a firing stores them."""
    with sqlite3.connect(path) as db:
        _run(db, chat, "run-reminder", "sched-1")
        _message(
            db,
            chat,
            "user",
            "Water the zucchini",
            "03",
            run_id="run-reminder",
            kind="scheduled_event",
        )
        _message(db, chat, "assistant", "Reminder: zucchini water", "04", run_id="run-reminder")


def _recall(path: Path, query: str) -> str:
    tools = RecallTools(path, FullAutoGate()).registry()
    result = asyncio.run(tools.call(_RUN, "memory_recall", {"query": query}))
    assert not result.is_error, result.text
    return result.text


def _waiting(path: Path) -> int:
    return sum(item.kind == "question" for item in read_needs_you(path).items)


def test_a_fired_reminder_keeps_its_owner_chat_in_recall(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 774)."""
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    chat = _owner_chat(path)
    assert "tomato" in _recall(path, "tomato")
    _fire(path, chat)
    assert "tomato" in _recall(path, "tomato")
    assert _recall(path, "zucchini") == "No past conversation matched."
    # Deleting the schedule leaves runs.schedule_id; a new owner turn follows.
    with sqlite3.connect(path) as db:
        _run(db, chat, "run-owner-2", None)
        _message(db, chat, "user", "Also basil", "05")
    assert "basil" in _recall(path, "basil")
    assert _recall(path, "zucchini") == "No past conversation matched."


def test_a_fired_reminder_never_answers_a_question(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 774)."""
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    chat = _owner_chat(path)
    assert _waiting(path) == 1
    _fire(path, chat)
    assert _waiting(path) == 1
    with sqlite3.connect(path) as db:
        _message(db, chat, "user", "One", "05")
    assert _waiting(path) == 0


def test_a_dedicated_schedule_chat_stays_out_of_recall(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 774): kind classifies the chat."""
    path = tmp_path / "maxd.sqlite3"
    initialize_database(path)
    chat = _owner_chat(path)
    with sqlite3.connect(path) as db:
        db.execute("UPDATE conversations SET kind = 'schedule' WHERE id = ?", (chat,))
    assert _recall(path, "tomato") == "No past conversation matched."
