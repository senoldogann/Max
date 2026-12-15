"""The run_commands migration: the policy column and the approvals rebuild (task 320)."""

import sqlite3
from pathlib import Path

import pytest

from maxd.approvals.types import categories_of, category_of
from maxd.store import db, migrations
from maxd.store.policy import PolicyStore

#: The run_commands migration's 1-based number, found by its column so a
#: migration that lands before it on main renumbers it without touching this test.
_RUN_COMMANDS_MIGRATION = 1 + next(
    index for index, sql in enumerate(migrations.MIGRATIONS) if 'ADD COLUMN "run_commands"' in sql
)


def test_a_fresh_store_inherits_and_checks_the_new_column(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    db.initialize_database(path)
    policy = PolicyStore(path).read()
    assert policy.revision == 1
    assert policy.choice_for("run_commands") == "inherit"
    with sqlite3.connect(path) as connection, connection:
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute("UPDATE permission_policy SET \"run_commands\" = 'sometimes'")
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('chat', 'x', 'now')"
        )
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at)"
            " VALUES ('run', 'chat', 'running', 'now')"
        )
        connection.execute(
            "INSERT INTO approvals (id, run_id, tool, category, categories_json, summary,"
            " target_json, status, created_at) VALUES ('card', 'run', 'shell_run',"
            " 'run_commands', '[\"run_commands\"]', 'Run commands', '{}', 'pending', 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO approvals (id, run_id, tool, category, categories_json, summary,"
                " target_json, status, created_at) VALUES ('other', 'run', 'x', 'shell',"
                " '[\"shell\"]', 'x', '{}', 'denied', 'now')"
            )
    assert category_of("run_commands") == "run_commands"
    assert categories_of(["run_commands", "send"], "run_commands") == ("send", "run_commands")


def _populate(connection: sqlite3.Connection) -> None:
    connection.execute(
        "INSERT INTO devices (id, name, token_hash, created_at, kind)"
        " VALUES (1, 'Phone', 'hash', 'now', 'paired')"
    )
    connection.execute(
        "INSERT INTO conversations (id, title, created_at) VALUES ('chat', 'Keep', 'now')"
    )
    for run in ("old", "live"):
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at)"
            " VALUES (?, 'chat', 'running', 'now')",
            (run,),
        )
    connection.execute(
        "INSERT INTO approvals (id, run_id, tool, category, categories_json, summary,"
        " target_json, status, created_at, decided_at, decided_by_device,"
        " decided_credential_kind) VALUES ('decided', 'old', 'browser_act', 'send',"
        " '[\"web_browsing\", \"send\"]', 'Send it', '{\"url\": \"x\"}', 'allowed',"
        " 'then', 'later', 1, 'device_proof')"
    )
    connection.execute(
        "INSERT INTO approvals (id, run_id, tool, category, categories_json, summary,"
        " target_json, status, created_at) VALUES ('waiting', 'live', 'memory_append',"
        " 'memory', '[\"memory\"]', 'Memory', '{}', 'pending', 'now')"
    )
    connection.execute("UPDATE permission_policy SET \"send\" = 'block', revision = 4 WHERE id = 1")


def test_a_populated_v30_store_keeps_every_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "maxd.sqlite3"
    shipped = migrations.MIGRATIONS
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped[: _RUN_COMMANDS_MIGRATION - 1])
    db.initialize_database(path)
    with sqlite3.connect(path) as connection, connection:
        _populate(connection)
        before = connection.execute("SELECT * FROM approvals ORDER BY id").fetchall()
    monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
    db.initialize_database(path)
    with sqlite3.connect(path) as connection:
        assert int(connection.execute("PRAGMA user_version").fetchone()[0]) == len(
            migrations.MIGRATIONS
        )
        assert connection.execute("SELECT * FROM approvals ORDER BY id").fetchall() == before
        indexes = {row[1] for row in connection.execute("PRAGMA index_list(approvals)")}
        assert {
            "approvals_status_created",
            "approvals_run_status",
            "approval_once_pending",
        } <= indexes
        # One pending card per run still holds after the rebuild.
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "INSERT INTO approvals (id, run_id, tool, category, categories_json, summary,"
                " target_json, status, created_at) VALUES ('second', 'live', 'x', 'memory',"
                " '[\"memory\"]', 'x', '{}', 'pending', 'now')"
            )
    policy = PolicyStore(path).read()
    assert policy.revision == 4
    assert policy.choice_for("send") == "block"
    assert policy.choice_for("run_commands") == "inherit"
