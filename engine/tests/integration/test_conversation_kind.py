"""A conversation's kind is stored, not derived from its runs (task 565).

The owner asked why schedules and engine jobs land in separate chats that
fill the chat list. Migration 23 stores ``conversations.kind``
(``chat``/``schedule``/``engine``) and backfills it from ``title_kind``
and the old run-derived origin; the API ``origin`` is mapped from the
kind, engine chats leave the list, and each engine job kind reuses one
conversation. A scheduled run inside an owner chat (task 566) must not
turn that chat into a scheduled one.
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import ConversationStore, db, migrations
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue


def _kinds(path: Path) -> dict[str, str]:
    with sqlite3.connect(path) as connection:
        return dict(connection.execute("SELECT id, kind FROM conversations").fetchall())


def test_migration_23_backfills_kind_from_title_kind_and_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:22])
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.executemany(
            "INSERT INTO conversations (id, title, created_at, title_kind)"
            " VALUES (?, ?, '2026-12-11', ?)",
            [
                ("owner", "Mine", "literal"),
                ("slot", None, "literal"),
                ("ideas", "Generate ideas", "ideas"),
                ("tidy", "Tidy up memory", "memory_tidy"),
                # An engine chat that somehow carries a scheduled run is
                # still an engine chat: title_kind wins over the old origin.
                ("ideas-scheduled", "Generate ideas", "ideas"),
            ],
        )
        connection.executemany(
            "INSERT INTO runs (id, conversation_id, status, created_at, schedule_id)"
            " VALUES (?, ?, 'finished', '2026-12-11', ?)",
            [("r1", "slot", "s1"), ("r2", "owner", None), ("r3", "ideas-scheduled", "s1")],
        )
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)

    assert _kinds(path) == {
        "owner": "chat",
        "slot": "schedule",
        "ideas": "engine",
        "tidy": "engine",
        "ideas-scheduled": "engine",
    }
    store = ConversationStore(path)
    origins = {}
    for conversation_id in ("owner", "slot", "ideas"):
        conversation = store.get_conversation(conversation_id)
        assert conversation is not None
        origins[conversation_id] = conversation.origin
    assert origins == {"owner": "chat", "slot": "scheduled", "ideas": "chat"}


def test_a_scheduled_run_in_an_owner_chat_keeps_it_a_chat(tmp_path: Path) -> None:
    store = ConversationStore(tmp_path / "maxd.sqlite3")
    chat = store.create_conversation("Mine")
    store.add_message(chat.id, "user", "Mine")
    # The shape task 566 stores: a run with a schedule_id in the owner's
    # own chat. The kind was set at creation and does not move.
    with sqlite3.connect(store.database_path) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, schedule_id)"
            " VALUES ('r1', ?, 'finished', '2026-12-14', 's1')",
            (chat.id,),
        )

    assert _kinds(store.database_path) == {chat.id: "chat"}
    summary = store.get_conversation_summary(chat.id)
    assert summary is not None
    assert summary.kind == "chat"
    assert summary.origin == "chat"
    assert [row.id for row in store.list_conversations(None)] == [chat.id]


def test_engine_chats_are_not_listed_but_open_by_id(tmp_path: Path) -> None:
    store = ConversationStore(tmp_path / "maxd.sqlite3")
    chat = store.create_conversation("Mine")
    store.add_message(chat.id, "user", "Mine")
    ideas = store.engine_conversation("Generate ideas", "ideas")
    store.add_message(ideas.id, "user", "Generate ideas")

    assert [row.id for row in store.list_conversations(None)] == [chat.id]
    assert store.list_conversations("Generate ideas") == []
    summary = store.get_conversation_summary(ideas.id)
    assert summary is not None
    assert summary.kind == "engine"
    assert [message.text for message in store.list_messages(ideas.id)] == ["Generate ideas"]


def test_each_engine_job_kind_reuses_one_conversation(tmp_path: Path) -> None:
    store = ConversationStore(tmp_path / "maxd.sqlite3")

    first = store.engine_conversation("Generate ideas", "ideas")
    second = store.engine_conversation("Generate ideas", "ideas")
    tidy = store.engine_conversation("Tidy up memory", "memory_tidy")

    assert second.id == first.id
    assert tidy.id != first.id
    assert _kinds(store.database_path) == {first.id: "engine", tidy.id: "engine"}


def test_a_scheduled_slot_stores_a_schedule_kind_chat(tmp_path: Path) -> None:
    store = ConversationStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    at = datetime.fromisoformat("2026-12-14T09:00:00Z")
    schedule = ScheduleStore(store.database_path).create(
        ScheduleSpec(prompt="Summarize", kind="once", run_at=at, approval_mode="full_auto"),
        datetime(2026, 12, 14, 8, 0, tzinfo=UTC),
    )
    run = enqueue(
        store.database_path,
        MessageRun(None, schedule.prompt, schedule.provider, "full_auto", DueSlot(schedule, at)),
    )

    assert run is not None
    assert _kinds(store.database_path) == {run.conversation_id: "schedule"}
    summary = store.get_conversation_summary(run.require_conversation_id())
    assert summary is not None
    assert summary.origin == "scheduled"
