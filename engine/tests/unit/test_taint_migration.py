"""The conversation taint migration: its column and its backfill (task 319)."""

import json
import sqlite3
from pathlib import Path

import pytest

from maxd.agent.taint import TOOL_TRUST, asks_when_tainted
from maxd.store import db, migrations
from maxd.store.conversation_taint import (
    ConversationMissingError,
    ConversationTaintStore,
    RunMissingError,
)
from maxd.store.migrations import KeyedMigration

_TAINT_ID = "m20261215120000_conversation_taint"


def _before_taint(keyed: tuple[KeyedMigration, ...]) -> tuple[KeyedMigration, ...]:
    """The keyed migrations a store had before the taint column existed."""
    return tuple(migration for migration in keyed if migration.id < _TAINT_ID)


def _tainted(path: Path) -> dict[str, int]:
    with sqlite3.connect(path) as connection:
        rows = connection.execute("SELECT id, tainted FROM conversations").fetchall()
    return {str(key): int(value) for key, value in rows}


def test_a_fresh_store_has_the_column_and_its_check(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('chat', 'x', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE conversations SET tainted = 2 WHERE id = 'chat'")
    assert _tainted(path) == {"chat": 0}
    assert not ConversationTaintStore(path).is_tainted("chat")


def _insert_chat(connection: sqlite3.Connection, key: str, tools: list[str]) -> None:
    connection.execute(
        "INSERT INTO conversations (id, title, created_at) VALUES (?, ?, 'now')", (key, key)
    )
    connection.execute(
        "INSERT INTO runs (id, conversation_id, status, created_at) VALUES (?, ?, 'done', 'now')",
        (f"run-{key}", key),
    )
    for index, tool in enumerate(tools):
        data = json.dumps({"type": "tool_call", "id": f"c{index}", "name": tool})
        connection.execute(
            "INSERT INTO run_events (run_id, type, data, created_at)"
            " VALUES (?, 'tool_call', ?, 'now')",
            (f"run-{key}", data),
        )


def test_existing_rows_backfill_from_their_tool_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.KEYED
    monkeypatch.setattr(migrations, "KEYED", _before_taint(shipped))
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        _insert_chat(connection, "browsed", ["memory_read", "browser_open"])
        _insert_chat(connection, "searched", ["web_search"])
        _insert_chat(connection, "looked", ["desktop_look"])
        _insert_chat(connection, "acted", ["desktop_act"])
        _insert_chat(connection, "calendared", ["calendar_events"])
        _insert_chat(connection, "reminded", ["reminders_list"])
        _insert_chat(connection, "remembered", ["memory_append", "goal_update"])
        _insert_chat(connection, "quiet", [])
        _insert_chat(connection, "broken", [])
        connection.execute(
            "INSERT INTO run_events (run_id, type, data, created_at)"
            " VALUES ('run-broken', 'tool_call', 'not json', 'now')"
        )
    monkeypatch.setattr(migrations, "KEYED", shipped)
    db.initialize_database(path)
    assert _tainted(path) == {
        "browsed": 1,
        "searched": 1,
        "looked": 1,
        "acted": 1,
        "calendared": 1,
        "reminded": 1,
        "remembered": 0,
        "quiet": 0,
        "broken": 0,
    }


#: Untrusted tools registered after the taint migration shipped (its tool
#: list is frozen): no chat stored before it can hold their calls, and every
#: later call is marked live by the taint wrapper (tasks 631 and 679).
_REGISTERED_AFTER_BACKFILL = frozenset({"desktop_clipboard_read", "history_search"})


def test_backfill_covers_every_tool_trust_source_in_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Astra's PR #312 review: web_fetch was missing from the backfill.

    One isolated chat per classified tool, upgraded from schema 26, so a
    source the migration list forgets cannot hide behind another tool in
    the same chat. Historical memory_recall counts too (next test), so it
    is the one conditional tool expected tainted here.
    """
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.KEYED
    monkeypatch.setattr(migrations, "KEYED", _before_taint(shipped))
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        for tool in TOOL_TRUST:
            _insert_chat(connection, tool, [tool])
    monkeypatch.setattr(migrations, "KEYED", shipped)
    db.initialize_database(path)
    # Contacts first exists after this migration. It is covered at the
    # actual read boundary by test_contacts_taint_is_stored_before_the_native_reader_runs.
    post_backfill_sources = {"contacts_lookup"} | _REGISTERED_AFTER_BACKFILL
    assert all(
        TOOL_TRUST[tool] == "untrusted" for tool in post_backfill_sources if tool in TOOL_TRUST
    )
    assert _tainted(path) == {
        tool: int(
            (trust == "untrusted" and tool not in post_backfill_sources) or tool == "memory_recall"
        )
        for tool, trust in TOOL_TRUST.items()
    }


def test_a_historical_memory_recall_recipient_starts_tainted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Astra's PR #312 review: old recall rows carry no hit provenance.

    The recipient chat never read outside content directly, but a hit may
    have come from a tainted chat, so the backfill marks it conservatively
    and its next tainted write requires review. New recalls stay
    conditional; only the historical rows are marked sight unseen.
    """
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.KEYED
    monkeypatch.setattr(migrations, "KEYED", _before_taint(shipped))
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        _insert_chat(connection, "recipient", ["memory_recall"])
        _insert_chat(connection, "quiet", [])
    monkeypatch.setattr(migrations, "KEYED", shipped)
    db.initialize_database(path)
    store = ConversationTaintStore(path)
    assert store.is_tainted("recipient")
    assert not store.is_tainted("quiet")
    assert asks_when_tainted("memory_write", store.is_tainted("recipient"))
    assert asks_when_tainted("schedule_create", store.is_tainted("recipient"))


def test_marking_never_clears_and_an_unknown_run_raises(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        _insert_chat(connection, "chat", [])
    store = ConversationTaintStore(path)
    # Review of task 319: no silent return that looks like a stored flag.
    with pytest.raises(RunMissingError):
        store.mark_run("no-such-run")
    assert _tainted(path) == {"chat": 0}
    store.mark_run("run-chat")
    store.mark_run("run-chat")
    assert store.is_tainted("chat")
    with pytest.raises(ConversationMissingError):
        store.is_tainted("missing")
