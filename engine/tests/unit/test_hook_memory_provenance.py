"""Task 633: historical hook provenance and the owner-evidence projection."""

import sqlite3
from pathlib import Path

import pytest

from maxd.schedules.hooks import hook_run_text
from maxd.store import db, migrations
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.memory_history import MemoryHistoryStore

_STAMP = "2026-12-14T12:00:00+00:00"
_LATER = "2026-12-14T12:10:00+00:00"


def _add_turn(
    connection: sqlite3.Connection,
    key: str,
    text: str,
    *,
    schedule: bool,
    linked: bool,
) -> None:
    connection.execute("INSERT INTO conversations (id, created_at) VALUES (?, ?)", (key, _STAMP))
    connection.execute(
        "INSERT INTO runs (id, conversation_id, status, created_at, schedule_id)"
        " VALUES (?, ?, 'done', ?, ?)",
        (f"run-{key}", key, _STAMP, "schedule-stable-id" if schedule else None),
    )
    connection.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id, kind)"
        " VALUES (?, ?, 'user', ?, ?, ?, ?)",
        (
            f"message-{key}",
            key,
            text,
            _STAMP,
            f"run-{key}" if linked else None,
            "scheduled_event" if linked and schedule else None,
        ),
    )


def test_upgrade_marks_only_stored_hook_turns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A seeded pre-fix database gets the follow-up keyed migration."""
    path = tmp_path / "max.sqlite3"
    shipped = migrations.KEYED
    monkeypatch.setattr(
        migrations, "KEYED", tuple(m for m in shipped if not m.id.endswith("_hook_taint"))
    )
    db.initialize_database(path)
    hook = hook_run_text("Check inventory", "Fixture: count 12")
    with sqlite3.connect(path) as connection:
        _add_turn(connection, "hook", hook, schedule=True, linked=True)
        _add_turn(
            connection,
            "empty-hook",
            hook_run_text("Check inventory", ""),
            schedule=True,
            linked=True,
        )
        _add_turn(connection, "legacy-hook", hook, schedule=True, linked=False)
        _add_turn(connection, "scheduled", "Check inventory", schedule=True, linked=True)
        _add_turn(connection, "owner-quote", hook, schedule=False, linked=True)
        _add_turn(connection, "already-tainted", "Existing flag", schedule=False, linked=True)
        connection.execute("UPDATE conversations SET tainted = 1 WHERE id = 'already-tainted'")
    monkeypatch.setattr(migrations, "KEYED", shipped)
    db.initialize_database(path)
    taint = ConversationTaintStore(path)
    assert {
        key
        for key in (
            "hook",
            "empty-hook",
            "legacy-hook",
            "scheduled",
            "owner-quote",
            "already-tainted",
        )
        if taint.is_tainted(key)
    } == {
        "hook",
        "empty-hook",
        "legacy-hook",
        "already-tainted",
    }


def test_memory_evidence_keeps_owner_followup_but_not_automated_turn(
    tmp_path: Path,
) -> None:
    path = tmp_path / "max.sqlite3"
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        hook = hook_run_text("Check inventory", "Fixture: count 12")
        _add_turn(connection, "hook", hook, schedule=True, linked=True)
        _add_turn(connection, "legacy-hook", hook, schedule=True, linked=False)
        _add_turn(connection, "owner-quote", hook, schedule=False, linked=True)
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('owner', 'hook', 'user', 'Owner follow-up.', ?)",
            ("2026-12-14T12:00:00.000001+00:00",),
        )
        connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, origin)"
            " VALUES ('idea', 'hook', 'user', 'Generated idea.', ?, 'idea')",
            (_LATER,),
        )
    store = MemoryHistoryStore(path)
    assert [text for text, _ in store.owner_messages("hook")] == ["Owner follow-up."]
    assert store.owner_messages("legacy-hook") == ()
    assert [text for text, _ in store.owner_messages("owner-quote")] == [hook]
