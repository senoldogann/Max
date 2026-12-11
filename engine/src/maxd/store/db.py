"""SQLite connection and migrations.

One SQLite file holds the whole store. Migrations are keyed by
``PRAGMA user_version``: append a new SQL statement to ``MIGRATIONS`` and
never edit one that has shipped.
"""

import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.store.search_backfill import backfill_search_text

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
    """
    CREATE TABLE goals (
        id TEXT PRIMARY KEY NOT NULL,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('tracking', 'active', 'done')),
        progress_note TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE schedules (
        id TEXT PRIMARY KEY NOT NULL,
        goal_id TEXT REFERENCES goals(id) ON DELETE RESTRICT,
        prompt TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('cron', 'once')),
        cron TEXT,
        run_at TEXT,
        timezone TEXT NOT NULL,
        needs_desktop INTEGER NOT NULL CHECK (needs_desktop IN (0, 1)),
        approval_mode TEXT NOT NULL CHECK (approval_mode IN ('full_auto', 'ask_risky')),
        provider TEXT NOT NULL
            CHECK (provider IN ('claude-subscription', 'claude-api', 'opencode-go')),
        enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
        last_slot TEXT,
        created_at TEXT NOT NULL,
        CHECK (
            (kind = 'cron' AND cron IS NOT NULL AND run_at IS NULL)
            OR (kind = 'once' AND cron IS NULL AND run_at IS NOT NULL)
        )
    );
    CREATE INDEX schedules_goal_id ON schedules(goal_id);
    """,
    """
    ALTER TABLE runs ADD COLUMN approval_mode TEXT NOT NULL DEFAULT 'full_auto'
        CHECK (approval_mode IN ('full_auto', 'ask_risky'));
    ALTER TABLE runs ADD COLUMN provider TEXT;
    ALTER TABLE runs ADD COLUMN schedule_id TEXT;
    """,
    """
    ALTER TABLE conversations ADD COLUMN approval_mode TEXT NOT NULL DEFAULT 'full_auto'
        CHECK (approval_mode IN ('full_auto', 'ask_risky'));
    CREATE TABLE approvals (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id),
        tool TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN ('payment', 'send', 'delete', 'system_settings')),
        summary TEXT NOT NULL,
        target_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'allowed', 'denied', 'expired')),
        created_at TEXT NOT NULL,
        decided_at TEXT,
        decided_by_device INTEGER REFERENCES devices(id)
    );
    CREATE INDEX approvals_status_created ON approvals(status, created_at);
    CREATE INDEX approvals_run_status ON approvals(run_id, status);
    CREATE UNIQUE INDEX approval_once_pending ON approvals(run_id) WHERE status = 'pending';
    """,
    """
    ALTER TABLE devices ADD COLUMN kind TEXT NOT NULL DEFAULT 'local'
        CHECK (kind IN ('local', 'paired'));
    ALTER TABLE devices ADD COLUMN pending_until REAL;
    ALTER TABLE devices ADD COLUMN tailscale_login TEXT;
    """,
    # APNs pushes: nullable and default-less, so existing device rows stay valid.
    # Merge order: the pairing migration above landed first on the same table;
    # this one appends after it and after every shipped migration.
    """
    ALTER TABLE devices ADD COLUMN push_token TEXT;
    ALTER TABLE devices ADD COLUMN push_environment TEXT;
    """,
    """
    ALTER TABLE conversations ADD COLUMN title_kind TEXT NOT NULL DEFAULT 'literal'
        CHECK (title_kind IN ('literal', 'ideas', 'memory_tidy'));
    """,
    """
    CREATE TABLE problem_reports (
        id TEXT PRIMARY KEY NOT NULL,
        platform TEXT NOT NULL CHECK (platform IN ('ios', 'macos')),
        body_json TEXT NOT NULL,
        device_id INTEGER NOT NULL REFERENCES devices(id),
        engine_version TEXT NOT NULL,
        received_at TEXT NOT NULL,
        body_sha256 TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('open', 'closed')),
        closed_by TEXT CHECK (length(closed_by) <= 512),
        closed_at TEXT,
        screenshot_bytes INTEGER NOT NULL CHECK (screenshot_bytes BETWEEN 0 AND 4194304),
        has_screenshot INTEGER NOT NULL CHECK (has_screenshot = (screenshot_bytes > 0)),
        CHECK (status = 'open' OR has_screenshot = 0)
    );
    CREATE INDEX problem_reports_status_received ON problem_reports(status, received_at);
    CREATE TABLE problem_report_admissions (
        device_id INTEGER NOT NULL REFERENCES devices(id),
        received_at REAL NOT NULL
    );
    CREATE INDEX problem_report_admissions_device_window
        ON problem_report_admissions(device_id, received_at);
    CREATE INDEX problem_report_admissions_expiry ON problem_report_admissions(received_at);
    """,
    """
    ALTER TABLE runs ADD COLUMN chat_started INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE messages ADD COLUMN run_id TEXT REFERENCES runs(id);
    CREATE UNIQUE INDEX messages_run_role ON messages(run_id, role) WHERE run_id IS NOT NULL;
    CREATE INDEX runs_status_conversation ON runs(status, conversation_id);
    """,
    # A device name the owner set by renaming: startup must not overwrite it
    # with the Mac's ComputerName.
    """
    ALTER TABLE devices ADD COLUMN name_set_by_owner INTEGER NOT NULL DEFAULT 0
        CHECK (name_set_by_owner IN (0, 1));
    """,
    # Permission policy (docs/permissions.md): one singleton row holding the
    # revision counter and the seven category overrides, all Inherit at
    # first so existing approval modes keep deciding. Additive only; the
    # approvals table is rebuilt by the later enforcement task, not here.
    """
    CREATE TABLE permission_policy (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        revision INTEGER NOT NULL CHECK (revision >= 1),
        "web_browsing" TEXT NOT NULL
            CHECK ("web_browsing" IN ('inherit', 'allow', 'ask', 'block')),
        "desktop_control" TEXT NOT NULL
            CHECK ("desktop_control" IN ('inherit', 'allow', 'ask', 'block')),
        "memory" TEXT NOT NULL
            CHECK ("memory" IN ('inherit', 'allow', 'ask', 'block')),
        "payment" TEXT NOT NULL
            CHECK ("payment" IN ('inherit', 'allow', 'ask', 'block')),
        "send" TEXT NOT NULL
            CHECK ("send" IN ('inherit', 'allow', 'ask', 'block')),
        "delete" TEXT NOT NULL
            CHECK ("delete" IN ('inherit', 'allow', 'ask', 'block')),
        "system_settings" TEXT NOT NULL
            CHECK ("system_settings" IN ('inherit', 'allow', 'ask', 'block'))
    );
    INSERT INTO permission_policy (
        id, revision, "web_browsing", "desktop_control", "memory", "payment",
        "send", "delete", "system_settings"
    ) VALUES (1, 1, 'inherit', 'inherit', 'inherit', 'inherit', 'inherit',
        'inherit', 'inherit');
    """,
    # Permission enforcement (docs/permissions.md): an approval carries
    # every applicable category, so rebuild approvals with the widened
    # category CHECK and the category set. SQLite's documented rebuild
    # order: foreign_keys off (in migrate, outside the transaction),
    # create the new table, copy, drop the old, rename, recreate the
    # indexes, foreign_key_check before commit (also in migrate). Each
    # old row backfills as the one-element set of its category; ids,
    # status, timestamps and device decisions are copied unchanged.
    """
    CREATE TABLE approvals_new (
        id TEXT PRIMARY KEY NOT NULL,
        run_id TEXT NOT NULL REFERENCES runs(id),
        tool TEXT NOT NULL,
        category TEXT NOT NULL CHECK (category IN (
            'web_browsing', 'desktop_control', 'memory', 'payment', 'send',
            'delete', 'system_settings'
        )),
        categories_json TEXT NOT NULL CHECK (
            json_type(categories_json) = 'array'
            AND json_array_length(categories_json) >= 1
        ),
        summary TEXT NOT NULL,
        target_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'allowed', 'denied', 'expired')),
        created_at TEXT NOT NULL,
        decided_at TEXT,
        decided_by_device INTEGER REFERENCES devices(id)
    );
    INSERT INTO approvals_new (
        id, run_id, tool, category, categories_json, summary, target_json,
        status, created_at, decided_at, decided_by_device
    )
    SELECT id, run_id, tool, category, json_array(category), summary,
        target_json, status, created_at, decided_at, decided_by_device
    FROM approvals;
    DROP TABLE approvals;
    ALTER TABLE approvals_new RENAME TO approvals;
    CREATE INDEX approvals_status_created ON approvals(status, created_at);
    CREATE INDEX approvals_run_status ON approvals(run_id, status);
    CREATE UNIQUE INDEX approval_once_pending ON approvals(run_id) WHERE status = 'pending';
    """,
    # Device proof (docs/device-proof.md): a paired device enrolls one
    # P-256 public key at pairing, and a loosening consumes a single-use
    # challenge bound to that device. Additive only; existing rows keep
    # a NULL key and cannot loosen until they re-pair.
    """
    ALTER TABLE devices ADD COLUMN proof_public_key TEXT;
    CREATE TABLE policy_challenges (
        challenge_id TEXT PRIMARY KEY NOT NULL,
        device_id INTEGER NOT NULL REFERENCES devices(id),
        nonce TEXT NOT NULL,
        expires_at REAL NOT NULL,
        consumed_at REAL
    );
    CREATE INDEX policy_challenges_device_expires
        ON policy_challenges(device_id, expires_at);
    """,
    # Hot paths (task 183, umbrella 181): the indexes the chat list, the
    # message list, run history, terminal errors and activity events were
    # scanning whole tables for, plus the stored folded text search runs
    # instr() over instead of a Python function per message. Additive
    # only; migrate() backfills the folded columns in the same
    # transaction, because SQLite cannot casefold like Python.
    # MIGRATION GATE: t3 confirms with the owner before this merges.
    """
    ALTER TABLE conversations ADD COLUMN title_search TEXT;
    ALTER TABLE conversations ADD COLUMN title_search_tr TEXT;
    ALTER TABLE messages ADD COLUMN search_text TEXT;
    ALTER TABLE messages ADD COLUMN search_text_tr TEXT;
    CREATE INDEX messages_conversation_created
        ON messages(conversation_id, created_at, id);
    CREATE INDEX runs_conversation_created ON runs(conversation_id, created_at);
    CREATE INDEX run_events_run_id ON run_events(run_id, id);
    """,
    # Approval decisions record how they were decided (task 215): a
    # decision signed with the device proof, or one a bearer alone
    # made on a device with no proof key. Additive; old rows keep
    # NULL, which reads as "not recorded".
    """
    ALTER TABLE approvals ADD COLUMN decided_credential_kind TEXT
        CHECK (decided_credential_kind IN ('bearer', 'device_proof'));
    """,
    # Migration 17, after task 215's device-proof migration 16.
    # Schedule failure rule (task 228): failures in a row per schedule,
    # reset by a success or by switching the schedule on; at ten the
    # schedule switches itself off. Additive only; existing schedules
    # start at zero.
    """
    ALTER TABLE schedules ADD COLUMN consecutive_failures INTEGER NOT NULL DEFAULT 0
        CHECK (consecutive_failures >= 0);
    """,
    # Rich replies v1 (task 272): one JSON array of typed items per assistant
    # message, and the envelope version that array was written with.
    # Nullable and default-less, so every existing row stays a plain text
    # message. Number 18 by the team decision (215 = 16, 228 = 17, 272 = 18),
    # so this entry must stay last: tasks 215 and 228 land before this one.
    """
    ALTER TABLE messages ADD COLUMN items_json TEXT;
    ALTER TABLE messages ADD COLUMN items_schema INTEGER;
    """,
    # Migration 19 (task 285), after task 272's migration 18: the system
    # prompt version a chat or scheduled run was built with
    # (maxd.agent.prompt.PROMPT_VERSION). Additive; older runs, and runs on
    # their own prompt (memory tidy, ideas), keep NULL.
    """
    ALTER TABLE runs ADD COLUMN prompt_version INTEGER CHECK (prompt_version >= 1);
    """,
)

#: The migration that added the folded search columns migrate() backfills.
_SEARCH_TEXT_MIGRATION = 15


class NewerDatabaseError(RuntimeError):
    """The store was written by a newer maxd than this one."""

    def __init__(self, stored_version: int, known_version: int) -> None:
        self.stored_version = stored_version
        self.known_version = known_version
        super().__init__(
            f"database schema version {stored_version} is newer than this maxd "
            f"knows ({known_version}); update Max, or restore the backup taken "
            "before the update"
        )


def _prepare(connection: sqlite3.Connection) -> sqlite3.Connection:
    # Writers run on worker threads next to SSE readers; a contended write
    # waits out sqlite3.connect's default 5 s busy timeout instead of
    # failing with "database is locked".
    connection.execute("PRAGMA foreign_keys = ON")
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


def migrate(connection: sqlite3.Connection) -> None:
    """Apply schema and version changes in one transaction on the slow path.

    A store from a newer maxd is refused untouched: running on a schema this
    build does not know could corrupt it.
    """
    stored = _version(connection)
    if stored > len(MIGRATIONS):
        raise NewerDatabaseError(stored, len(MIGRATIONS))
    if stored == len(MIGRATIONS):
        return
    # The documented table-rebuild order needs foreign_keys off before
    # the transaction starts (the pragma is a no-op inside one) and a
    # foreign_key_check before commit; it is restored either way.
    connection.execute("PRAGMA foreign_keys = OFF")
    try:
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            stored = _version(connection)
            if stored > len(MIGRATIONS):
                raise NewerDatabaseError(stored, len(MIGRATIONS))
            for version, sql in enumerate(MIGRATIONS[stored:], start=stored + 1):
                _execute_migration(connection, sql)
                if version == _SEARCH_TEXT_MIGRATION:
                    backfill_search_text(connection)
                connection.execute(f"PRAGMA user_version = {version}")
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
    # more migrations (tests monkeypatching MIGRATIONS) re-checks.
    return str(database_path.resolve()), stat.st_dev, stat.st_ino, len(MIGRATIONS)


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
