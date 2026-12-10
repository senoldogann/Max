"""SQLite connection and migrations.

One SQLite file holds the whole store. Migrations are keyed by
``PRAGMA user_version``: append a new SQL statement to ``MIGRATIONS`` and
never edit one that has shipped.
"""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

MIGRATIONS: tuple[str, ...] = (
    """
    CREATE TABLE devices (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        token_hash TEXT NOT NULL UNIQUE,
        created_at TEXT NOT NULL,
        revoked_at TEXT
    )
    """,
    """
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        role TEXT NOT NULL,
        text TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        status TEXT NOT NULL,
        created_at TEXT NOT NULL,
        finished_at TEXT
    );
    CREATE TABLE run_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES runs(id),
        type TEXT NOT NULL,
        data TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
)


def connect(database_path: Path) -> sqlite3.Connection:
    """Open the store, creating its directory if needed."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path)
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def migrate(connection: sqlite3.Connection) -> None:
    """Apply every migration newer than the database user_version."""
    version = cast(int, connection.execute("PRAGMA user_version").fetchone()[0])
    for index, sql in enumerate(MIGRATIONS[version:], start=version + 1):
        with connection:
            connection.executescript(sql)
            connection.execute(f"PRAGMA user_version = {index}")


def initialize_database(database_path: Path) -> None:
    """Create the store file and bring it to the latest migration."""
    with closing(connect(database_path)) as connection:
        migrate(connection)
