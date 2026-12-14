"""A fresh database migrates to exactly the recorded schema.

The fixture was recorded once from main before the migrations moved out
of ``store.db`` into ``store.migrations`` (task 289), so the move is
proven a no-op. A new migration changes the schema on purpose: update
the fixture in the same PR, which puts the schema diff in review.
"""

import sqlite3
from pathlib import Path

from maxd.store import db, migrations

FIXTURE = Path(__file__).parent.parent / "fixtures" / "schema_migration_28.sql"


def _schema_dump(connection: sqlite3.Connection) -> str:
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    lines: list[str] = []
    for type_, name, table, sql in rows:
        lines.append(f"-- {type_} {name} on {table}")
        lines.append((sql or "-- (implicit)") + ";")
        lines.append("")
    return "\n".join(lines)


def test_fresh_database_matches_the_recorded_schema() -> None:
    with sqlite3.connect(":memory:") as connection:
        db.migrate(connection)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        assert version == len(migrations.MIGRATIONS) == 28
        assert _schema_dump(connection) == FIXTURE.read_text()


def test_no_placeholder_migrations_and_taint_follows_migration_26() -> None:
    # Postoffice msg 3786: no reserved numbers, no placeholder
    # migrations. #378's real migration 26 is followed directly by this
    # PR's taint (27) and run_commands (28).
    assert all(sql.strip() != "SELECT 1;" for sql in migrations.MIGRATIONS)
    assert "parent_id" in migrations.MIGRATIONS[25]
    assert "tainted" in migrations.MIGRATIONS[26]
    assert "run_commands" in migrations.MIGRATIONS[27]
