"""A fresh database migrates to exactly the recorded schema.

The fixture was recorded once from main before the migrations moved out
of ``store.db`` into ``store.migrations`` (task 289), so the move is
proven a no-op. A new migration changes the schema on purpose: update
the fixture in the same PR, which puts the schema diff in review.
"""

import sqlite3
from pathlib import Path

from maxd.store import db, migrations

FIXTURE = Path(__file__).parent.parent / "fixtures" / "schema_migration_20.sql"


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
        assert version == len(migrations.MIGRATIONS) == 20
        assert _schema_dump(connection) == FIXTURE.read_text()
