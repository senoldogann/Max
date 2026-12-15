"""A fresh database migrates to exactly the generated schema fixture.

The fixture is written by ``scripts/generate_schema_fixture.py`` and carries
``-- user_version <N>`` on its first line. A new migration changes the schema
on purpose: run the generator in the same PR, which puts the schema diff in
review; ``finish_merge.sh`` regenerates it after a merge.
"""

import sqlite3
from pathlib import Path

import pytest

from maxd.store import db, migrations
from maxd.store.skills_migration import SKILLS_SCHEMA
from support.schema_fixture import schema_dump

FIXTURE = Path(__file__).parent.parent / "fixtures" / "schema.sql"


def test_fresh_database_matches_the_recorded_schema() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    header, _, body = text.partition("\n")
    with sqlite3.connect(":memory:") as connection:
        db.migrate(connection)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == migrations.known_count()
        assert header == f"-- user_version {migrations.known_count()}"
        assert body == schema_dump(connection)


def test_skills_upgrade_keeps_the_existing_scheduler_hold(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Task 236 merge review: scheduler hold and skills must not share a version."""
    shipped = migrations.MIGRATIONS
    prior = shipped[: shipped.index(SKILLS_SCHEMA)]
    with sqlite3.connect(":memory:") as connection:
        with monkeypatch.context() as earlier:
            earlier.setattr(migrations, "MIGRATIONS", prior)
            db.migrate(connection)
        connection.execute(
            "INSERT INTO scheduler_state (id, paused, updated_at) VALUES (1, 1, 'fixture')"
        )
        connection.commit()
        db.migrate(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (migrations.known_count(),)
        assert connection.execute(
            "SELECT paused, updated_at FROM scheduler_state WHERE id = 1"
        ).fetchone() == (1, "fixture")
        assert connection.execute("SELECT COUNT(*) FROM saved_skills").fetchone() == (0,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_the_video_migration_keeps_existing_attachment_rows() -> None:
    """Task 574: rebuilding attachments for the video kind loses no row."""
    shipped = migrations.MIGRATIONS
    with sqlite3.connect(":memory:") as connection:
        with pytest.MonkeyPatch.context() as earlier:
            earlier.setattr(migrations, "MIGRATIONS", shipped[:-1])
            db.migrate(connection)
        connection.execute("INSERT INTO conversations (id, created_at) VALUES ('chat', 'fixture')")
        connection.execute(
            "INSERT INTO attachments (id, conversation_id, message_id, kind, name,"
            " media_type, byte_size, sha256, width, height, page_count, created_at, run_id)"
            " VALUES ('photo', 'chat', NULL, 'image', 'photo.jpg', 'image/jpeg', 10,"
            " 'digest', 4, 4, NULL, 'fixture', 'run-1')"
        )
        connection.commit()
        db.migrate(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (len(shipped),)
        assert connection.execute(
            "SELECT kind, byte_size, width, run_id FROM attachments WHERE id = 'photo'"
        ).fetchone() == ("image", 10, 4, "run-1")
        connection.execute(
            "INSERT INTO attachments (id, conversation_id, message_id, kind, name,"
            " media_type, byte_size, sha256, width, height, page_count, created_at, run_id)"
            " VALUES ('clip', 'chat', NULL, 'video', 'clip.mp4', 'video/mp4', 209715200,"
            " 'digest', NULL, NULL, NULL, 'fixture', NULL)"
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


#: main's last migration at the task 574 merge, which stable-20261215
#: shipped: task 452's ``run_artifacts``.
MAIN_LAST_VERSION = 35


def _tables(connection: sqlite3.Connection) -> set[str]:
    rows: list[tuple[str]] = connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'"
    ).fetchall()
    return {name for (name,) in rows}


def test_a_database_at_mains_last_version_gains_the_branch_tables() -> None:
    """Task 574 security review: the branch reused migration 35, which
    main had given ``run_artifacts``, so a stable-20261215 database
    (user_version 35) upgraded with no ``media`` table. Main's entries
    come first; the branch's run after them."""
    shipped = migrations.MIGRATIONS
    with sqlite3.connect(":memory:") as connection:
        with pytest.MonkeyPatch.context() as earlier:
            earlier.setattr(migrations, "MIGRATIONS", shipped[:MAIN_LAST_VERSION])
            db.migrate(connection)
        assert "run_artifacts" in _tables(connection)
        assert "media" not in _tables(connection)
        connection.execute("INSERT INTO conversations (id, created_at) VALUES ('chat', 'fixture')")
        connection.commit()
        db.migrate(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (len(shipped),)
        assert {"run_artifacts", "media", "attachments"} <= _tables(connection)
        connection.execute(
            "INSERT INTO attachments (id, conversation_id, message_id, kind, name,"
            " media_type, byte_size, sha256, width, height, page_count, created_at, run_id)"
            " VALUES ('clip', 'chat', NULL, 'video', 'clip.mp4', 'video/mp4', 10,"
            " 'digest', NULL, NULL, NULL, 'fixture', NULL)"
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
