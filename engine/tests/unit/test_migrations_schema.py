"""A fresh database migrates to exactly the generated schema fixture.

The fixture is written by ``scripts/generate_schema_fixture.py`` and carries
``-- user_version <N>`` on its first line. A new migration changes the schema
on purpose: run the generator in the same PR, which puts the schema diff in
review; ``finish_merge.sh`` regenerates it after a merge.
"""

import sqlite3
from pathlib import Path

from maxd.store import db, migrations
from support.schema_fixture import schema_dump

FIXTURE = Path(__file__).parent.parent / "fixtures" / "schema.sql"


def test_fresh_database_matches_the_recorded_schema() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    header, _, body = text.partition("\n")
    with sqlite3.connect(":memory:") as connection:
        db.migrate(connection)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == len(migrations.MIGRATIONS)
        assert header == f"-- user_version {len(migrations.MIGRATIONS)}"
        assert body == schema_dump(connection)


def test_no_placeholder_migrations_and_taint_follows_migration_29() -> None:
    # Postoffice msg 3786: no reserved numbers, no placeholder
    # migrations. Main's real migrations 27 (attachments), 28 (history)
    # and 29 (scheduler hold) are followed directly by this PR's taint
    # (30) and run_commands (31).
    assert all(sql.strip() != "SELECT 1;" for sql in migrations.MIGRATIONS)
    assert "parent_id" in migrations.MIGRATIONS[25]
    assert "attachments" in migrations.MIGRATIONS[26]
    assert "tool_digest" in migrations.MIGRATIONS[27]
    assert "scheduler_state" in migrations.MIGRATIONS[28]
    assert "tainted" in migrations.MIGRATIONS[29]
    assert "run_commands" in migrations.MIGRATIONS[30]
