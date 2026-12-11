"""Migration 12 adds the policy table without touching existing data."""

import sqlite3
from pathlib import Path

import pytest

from maxd.store import db
from maxd.store.policy import (
    CATEGORIES,
    PolicyCorruptError,
    PolicyLooseningError,
    PolicyStore,
)


def _version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def test_migration_12_on_an_empty_store(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    assert len(db.MIGRATIONS) == 12
    with sqlite3.connect(path) as connection:
        assert _version(connection) == 12
    policy = PolicyStore(path).read()
    assert policy.revision == 1
    assert [row.category for row in policy.categories] == list(CATEGORIES)
    assert {row.choice for row in policy.categories} == {"inherit"}


def test_migration_12_on_a_populated_v11_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    shipped = db.MIGRATIONS
    monkeypatch.setattr(db, "MIGRATIONS", shipped[:11])
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        assert _version(connection) == 11
        connection.execute(
            "INSERT INTO devices (id, name, token_hash, created_at, kind)"
            " VALUES (1, 'Mac', 'hash', '2026-12-11', 'local')"
        )
        connection.execute(
            "INSERT INTO conversations (id, title, created_at)"
            " VALUES ('chat', 'Keep me', '2026-12-11')"
        )
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at)"
            " VALUES ('run', 'chat', 'finished', '2026-12-11')"
        )
        connection.execute(
            "INSERT INTO approvals (id, run_id, tool, category, summary, target_json,"
            " status, created_at) VALUES ('card', 'run', 'browser_act', 'send',"
            " 'Send it', '{}', 'denied', '2026-12-11')"
        )
    monkeypatch.setattr(db, "MIGRATIONS", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert _version(connection) == 12
        assert connection.execute("SELECT title FROM conversations").fetchone() == ("Keep me",)
        # The approvals table is not rebuilt in this slice.
        columns = [row[1] for row in connection.execute("PRAGMA table_info(approvals)")]
        assert "category" in columns
        assert connection.execute("SELECT category, status FROM approvals").fetchone() == (
            "send",
            "denied",
        )
    assert PolicyStore(path).read().revision == 1


def test_a_corrupt_stored_choice_reads_as_invalid_and_blocks(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute("UPDATE permission_policy SET \"payment\" = 'sometimes' WHERE id = 1")
    policy = PolicyStore(path).read()
    assert policy.choice_for("payment") == "invalid"
    # A weaker patch is a loosening of the blocked corrupt row; Block repairs it.
    with pytest.raises(PolicyLooseningError):
        PolicyStore(path).patch("payment", "ask", 1)
    repaired = PolicyStore(path).patch("payment", "block", 1)
    assert repaired.revision == 2
    assert repaired.choice_for("payment") == "block"


def test_a_missing_policy_row_fails_closed(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        connection.execute("DELETE FROM permission_policy WHERE id = 1")
    with pytest.raises(PolicyCorruptError):
        PolicyStore(path).read()
