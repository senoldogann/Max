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


def test_no_placeholder_migrations_and_taint_follows_main_migrations() -> None:
    # Postoffice msg 3786: no reserved numbers, no placeholder
    # migrations. Main's numbered list is closed at 38; this PR's taint and
    # run_commands migrations are keyed modules that run after it (task 650).
    assert all(sql.strip() != "SELECT 1;" for sql in migrations.MIGRATIONS)
    assert "parent_id" in migrations.MIGRATIONS[25]
    assert "attachments" in migrations.MIGRATIONS[26]
    assert "tool_digest" in migrations.MIGRATIONS[27]
    assert "scheduler_state" in migrations.MIGRATIONS[28]
    assert "run_resumes" in migrations.MIGRATIONS[29]
    assert "memory_changes" in migrations.MIGRATIONS[31]
    assert "attachments_drawn" in migrations.MIGRATIONS[32]
    assert "activity_title" in migrations.MIGRATIONS[33]
    assert "run_artifacts" in migrations.MIGRATIONS[34]
    assert "created_by" in migrations.MIGRATIONS[35]
    assert "reply_to_message_id" in migrations.MIGRATIONS[36]
    assert "mail_drafts" in migrations.MIGRATIONS[37]
    assert len(migrations.MIGRATIONS) == migrations.NUMBERED_COUNT
    keyed = {migration.id: migration.sql for migration in migrations.KEYED}
    assert "tainted" in keyed["m20261215120000_conversation_taint"]
    assert "run_commands" in keyed["m20261215120100_run_commands_category"]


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
