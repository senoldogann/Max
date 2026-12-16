"""Migrations 12, 13 and 14: the policy table, the approvals rebuild, device proof.

Migration 15 (hot-path indexes and folded search text) has its own
tests in test_store_hot_paths.py; the version assertions here track
the latest migration.
"""

import sqlite3
from pathlib import Path

import pytest

from maxd.store import db, migrations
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
    with sqlite3.connect(path) as connection:
        assert _version(connection) == migrations.known_count()
    policy = PolicyStore(path).read()
    assert policy.revision == 1
    assert [row.category for row in policy.categories] == list(CATEGORIES)
    assert {row.choice for row in policy.categories} == {"inherit"}


def test_migration_12_on_a_populated_v11_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:11])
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
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert _version(connection) == migrations.known_count()
        assert connection.execute("SELECT title FROM conversations").fetchone() == ("Keep me",)
        columns = [row[1] for row in connection.execute("PRAGMA table_info(approvals)")]
        assert "categories_json" in columns
        assert connection.execute(
            "SELECT category, categories_json, status FROM approvals"
        ).fetchone() == ("send", '["send"]', "denied")
    assert PolicyStore(path).read().revision == 1


def test_migration_14_on_an_empty_store(tmp_path: Path) -> None:
    """The proof column and the challenges table arrive on a fresh store."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert _version(connection) == migrations.known_count()
        columns = {row[1] for row in connection.execute("PRAGMA table_info(devices)")}
        assert "proof_public_key" in columns
        challenge_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(policy_challenges)")
        }
        assert challenge_columns == {
            "challenge_id",
            "device_id",
            "nonce",
            "expires_at",
            "consumed_at",
        }
        assert connection.execute("SELECT COUNT(*) FROM policy_challenges").fetchone() == (0,)
    assert PolicyStore(path).read().revision == 1


def test_migration_14_on_a_populated_v13_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Devices and policy choices survive; old rows stay keyless."""
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:13])
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        assert _version(connection) == 13
        connection.execute(
            "INSERT INTO devices (id, name, token_hash, created_at, kind)"
            " VALUES (1, 'Mac', 'hash', '2026-12-11', 'local')"
        )
        connection.execute(
            "INSERT INTO devices (id, name, token_hash, created_at, kind)"
            " VALUES (2, 'Phone', 'hash2', '2026-12-11', 'paired')"
        )
        connection.execute("UPDATE permission_policy SET \"payment\" = 'ask' WHERE id = 1")
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert _version(connection) == migrations.known_count()
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute(
            "SELECT id, proof_public_key FROM devices ORDER BY id"
        ).fetchall() == [(1, None), (2, None)]
    policy = PolicyStore(path).read()
    assert policy.revision == 1
    assert policy.choice_for("payment") == "ask"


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


_V12_ROWS: list[tuple[str, str, str, str, str | None, int | None]] = [
    ("pending-card", "run-pending", "send", "pending", None, None),
    ("allowed-card", "run-allowed", "payment", "allowed", "2026-12-11T01:00:00", 1),
    ("denied-card", "run-denied", "delete", "denied", "2026-12-11T02:00:00", 1),
    ("expired-card", "run-expired", "system_settings", "expired", "2026-12-11T03:00:00", None),
]


def _populate_v12(path: Path) -> None:
    with sqlite3.connect(path) as connection, connection:
        assert _version(connection) == 12
        connection.execute(
            "INSERT INTO devices (id, name, token_hash, created_at, kind)"
            " VALUES (1, 'Mac', 'hash', '2026-12-11', 'local')"
        )
        connection.execute(
            "INSERT INTO conversations (id, title, created_at)"
            " VALUES ('chat', 'Keep me', '2026-12-11')"
        )
        for card, run, category, status, decided_at, device in _V12_ROWS:
            connection.execute(
                "INSERT INTO runs (id, conversation_id, status, created_at)"
                " VALUES (?, 'chat', 'finished', '2026-12-11')",
                (run,),
            )
            connection.execute(
                "INSERT INTO approvals (id, run_id, tool, category, summary, target_json,"
                " status, created_at, decided_at, decided_by_device)"
                " VALUES (?, ?, 'browser_act', ?, 'Summary', '{}', ?,"
                " '2026-12-11T00:00:00', ?, ?)",
                (card, run, category, status, decided_at, device),
            )


def test_migration_13_on_a_populated_v12_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rebuild preserves ids, decisions and indexes for every status."""
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:12])
    db.initialize_database(path)
    _populate_v12(path)
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert _version(connection) == migrations.known_count()
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        stored = connection.execute(
            "SELECT id, run_id, category, categories_json, status, created_at,"
            " decided_at, decided_by_device FROM approvals ORDER BY id"
        ).fetchall()
        assert stored == [
            (card, run, category, f'["{category}"]', status, "2026-12-11T00:00:00", at, device)
            for card, run, category, status, at, device in sorted(_V12_ROWS)
        ]
        indexes = {row[1] for row in connection.execute("PRAGMA index_list(approvals)")}
        assert {
            "approvals_status_created",
            "approvals_run_status",
            "approval_once_pending",
        } <= indexes
        # The widened CHECK takes a tool category, and the set is required.
        with connection:
            connection.execute(
                "INSERT INTO approvals (id, run_id, tool, category, categories_json,"
                " summary, target_json, status, created_at) VALUES ('new-card',"
                " 'run-allowed', 'desktop_act', 'desktop_control',"
                " '[\"desktop_control\", \"send\"]', 'Summary', '{}', 'allowed',"
                " '2026-12-11T04:00:00')"
            )
        with pytest.raises(sqlite3.IntegrityError), connection:
            connection.execute(
                "INSERT INTO approvals (id, run_id, tool, category, categories_json,"
                " summary, target_json, status, created_at) VALUES ('bad-card',"
                " 'run-allowed', 'desktop_act', 'desktop_control', '[]',"
                " 'Summary', '{}', 'allowed', '2026-12-11T04:00:00')"
            )


def test_never_ask_migration_defaults_off_and_widens_decided_kind(tmp_path: Path) -> None:
    """Task 830: the mode starts off and approvals accept its marker."""
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    assert PolicyStore(path).read().never_ask is False
    with sqlite3.connect(path) as connection:
        sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'approvals'"
        ).fetchone()[0]
        assert "'never_ask'" in sql
        policy_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'permission_policy'"
        ).fetchone()[0]
        assert "never_ask" in policy_sql


def test_corrupt_never_ask_value_fails_closed() -> None:
    """Task 830: a stored mode outside {0, 1} can never read as on."""
    from maxd.store.policy import policy_from_row

    row = (1, *["inherit"] * len(CATEGORIES), 2)
    with pytest.raises(PolicyCorruptError):
        policy_from_row(row)
