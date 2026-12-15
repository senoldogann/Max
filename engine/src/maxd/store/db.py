"""SQLite connection and the migration runner.

The migration SQL lives in ``store.migrations``; this module opens the
store and applies the migrations a database has not seen yet.
"""

import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.store import migration_ledger as ledger
from maxd.store import migrations
from maxd.store.search_backfill import backfill_search_text

#: The migration that added the folded search columns migrate() backfills.
_SEARCH_TEXT_MIGRATION = 15


class NewerDatabaseError(RuntimeError):
    """The store was written by a newer maxd than this one.

    Either its ``user_version`` passes the migrations this build knows, or it
    records keyed migrations this build lacks (``unknown_ids``), as a build
    from a branch that never reached ``main`` would leave behind.
    """

    def __init__(
        self, stored_version: int, known_version: int, unknown_ids: tuple[str, ...] = ()
    ) -> None:
        self.stored_version = stored_version
        self.known_version = known_version
        self.unknown_ids = unknown_ids
        detail = (
            f"records migrations this maxd does not know ({', '.join(unknown_ids)})"
            if unknown_ids
            else f"is newer than this maxd knows ({known_version})"
        )
        super().__init__(
            f"database schema version {stored_version} {detail}; update Max, or "
            "restore the backup taken before the update"
        )


def _prepare(connection: sqlite3.Connection) -> sqlite3.Connection:
    # Writers run on worker threads next to SSE readers; a contended write
    # waits out sqlite3.connect's default 5 s busy timeout instead of
    # failing with "database is locked".
    connection.execute("PRAGMA foreign_keys = ON")
    # Deleted content is zeroed, not just unlinked, so an erased row does
    # not linger in free pages (task 637). The pragma is per-connection
    # and its build default varies, so every connection sets it here.
    connection.execute("PRAGMA secure_delete = ON")
    return connection


def connect(database_path: Path) -> sqlite3.Connection:
    """Open the store, creating its directory if needed."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    return _prepare(sqlite3.connect(database_path))


def connect_existing(database_path: Path) -> sqlite3.Connection:
    """Open an existing store with writes allowed but never create or migrate it."""
    connection = sqlite3.connect(database_path.resolve().as_uri() + "?mode=rw", uri=True)
    return _prepare(connection)


def _version(connection: sqlite3.Connection) -> int:
    return cast(int, connection.execute("PRAGMA user_version").fetchone()[0])


def _execute_migration(connection: sqlite3.Connection, sql: str) -> None:
    # executescript would commit the open transaction before running the migration.
    # Split the trusted migration source only at complete SQLite statements.
    start = 0
    for end, char in enumerate(sql, start=1):
        if char == ";" and sqlite3.complete_statement(sql[start:end]):
            connection.execute(sql[start:end])
            start = end
    if sql[start:].strip():
        connection.execute(sql[start:])


def _keyed_plan(connection: sqlite3.Connection, stored: int) -> ledger.KeyedPlan:
    """The keyed migrations ``connection`` still needs; refuses unknown ones."""
    known = migrations.known_count()
    if stored > known:
        raise NewerDatabaseError(stored, known)
    keyed = [migration.id for migration in migrations.known_keyed()]
    plan = ledger.plan_keyed(
        stored, len(migrations.MIGRATIONS), keyed, ledger.applied_ids(connection)
    )
    if plan.unknown:
        raise NewerDatabaseError(stored, known, plan.unknown)
    return plan


def _apply_numbered(connection: sqlite3.Connection, stored: int) -> int:
    for version, sql in enumerate(migrations.MIGRATIONS[stored:], start=stored + 1):
        _execute_migration(connection, sql)
        if version == _SEARCH_TEXT_MIGRATION:
            backfill_search_text(connection)
        connection.execute(f"PRAGMA user_version = {version}")
    return max(stored, len(migrations.MIGRATIONS))


def _apply_keyed(connection: sqlite3.Connection, version: int, pending: tuple[str, ...]) -> None:
    by_id = {migration.id: migration for migration in migrations.known_keyed()}
    for migration_id in pending:
        migration = by_id[migration_id]
        _execute_migration(connection, migration.sql)
        if migration.backfill is not None:
            migration.backfill(connection)
        ledger.record(connection, migration_id)
        version += 1
        connection.execute(f"PRAGMA user_version = {version}")


def migrate(connection: sqlite3.Connection) -> None:
    """Apply schema and version changes in one transaction on the slow path.

    The numbered list runs by ``user_version``; keyed migrations then run in
    id order, each one this store's ledger does not record yet, so one that
    landed late still runs exactly once. A store from a newer maxd, or one
    that records a keyed migration this build lacks, is refused untouched:
    running on a schema this build does not know could corrupt it.
    """
    stored = _version(connection)
    if not _keyed_plan(connection, stored).pending and stored >= len(migrations.MIGRATIONS):
        return
    # The documented table-rebuild order needs foreign_keys off before
    # the transaction starts (the pragma is a no-op inside one) and a
    # foreign_key_check before commit; it is restored either way.
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            stored = _version(connection)
            pending = _keyed_plan(connection, stored).pending
            version = _apply_numbered(connection, stored)
            _apply_keyed(connection, version, pending)
            violations = connection.execute("PRAGMA foreign_key_check").fetchall()
            if violations:
                raise RuntimeError("migration left foreign key violations; rolled back")
    finally:
        connection.execute("PRAGMA foreign_keys = ON")


_initialized: set[tuple[str, int, int, int]] = set()
_initialize_lock = threading.Lock()


def _store_key(database_path: Path) -> tuple[str, int, int, int] | None:
    try:
        stat = database_path.stat()
    except OSError:
        return None
    # The migration count is part of the key so a process that learns of
    # more migrations (tests monkeypatching migrations.MIGRATIONS) re-checks.
    return str(database_path.resolve()), stat.st_dev, stat.st_ino, migrations.known_count()


def initialize_database(database_path: Path) -> None:
    """Create the store file and bring it to the latest migration, once.

    Startup calls this explicitly. Store methods still call it first, so
    a store used without the app (tests, scripts) works, but after the
    first call for a given file it is a stat and a set lookup: every
    streamed delta used to pay a connection plus a ``user_version``
    read before its own insert (task 183). A replaced file (new inode)
    initializes again; a schema upgraded under a running process is
    not re-checked, which two maxd versions sharing one store already
    cannot survive.

    The journal mode is set on that first call too: WAL lets SSE
    readers and the delta writer proceed together and measured fastest
    per committed event in bench/store_hot_paths.py, at the default
    synchronous=FULL, so a committed chat survives a power loss.
    """
    if _store_key(database_path) in _initialized:
        return
    with _initialize_lock:
        if _store_key(database_path) in _initialized:
            return
        with closing(connect(database_path)) as connection:
            migrate(connection)
            connection.execute("PRAGMA journal_mode = WAL")
        key = _store_key(database_path)
        if key is not None:
            _initialized.add(key)
