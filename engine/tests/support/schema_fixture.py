"""Render Max's migrated schema as the committed fixture text."""

import sqlite3

VERSION_HEADER = "-- user_version "


def schema_dump(connection: sqlite3.Connection) -> str:
    """The deterministic ``sqlite_master`` dump of ``connection``."""
    rows = connection.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
    ).fetchall()
    lines: list[str] = []
    for type_, name, table, sql in rows:
        lines.append(f"-- {type_} {name} on {table}")
        lines.append((sql or "-- (implicit)") + ";")
        lines.append("")
    return "\n".join(lines)


def fixture_text(connection: sqlite3.Connection) -> str:
    """The fixture file for ``connection``: the version header, then the schema dump."""
    version = int(connection.execute("PRAGMA user_version").fetchone()[0])
    return f"{VERSION_HEADER}{version}\n{schema_dump(connection)}"
