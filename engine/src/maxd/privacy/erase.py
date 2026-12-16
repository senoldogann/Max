"""Erase Max's data from one data dir and unpair every paired device.

The erase is the owner's own action: the Mac confirms it with the word it
types, a paired device adds a signed device proof on top (``docs/privacy.md``),
spent by :func:`consume_erase_proof` before anything stops or goes. It
removes the store's rows, the files a run wrote, the browser profile and the
backups, reseeds IDENTITY.md, SOUL.md and MEMORY.md from the shipped templates, and
revokes every paired device in one transaction. The app's own settings and
this Mac's local credential stay, so Max keeps running and the Mac app stays
connected.

Nothing raises once the rows are committed: a scrub, a file or a reseed that
fails is named in ``failed_paths``, so the caller always goes on to close the
revoked devices' sessions (review-386 finding 1).

The data dir is always passed in explicitly; there is no default, so a test
or a script can only ever erase the directory it names.
"""

import logging
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, ExitStack, closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from maxd.erase_generation import ERASE_GENERATION
from maxd.memory.files import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.nightly_health import HEALTH_REPORT_LOCK
from maxd.privacy.erase_files import erase_files
from maxd.settings import Settings
from maxd.store.db import connect
from maxd.store.device_proof import DeviceProof, verify_and_consume_proof
from maxd.store.policy import CATEGORIES

logger = logging.getLogger(__name__)

#: Deleted in this order, so every foreign key is already gone: a row that
#: points at a run, a message or a conversation goes before it (the reflection
#: failure rows at their conversation, secret_requests,
#: run_resumes, skill proposals and invocations, run_events and run_artifacts at their run,
#: attachments at its message and its chat, a Mail draft's replies at the draft
#: and the draft at its run and chat), a skill's revisions go before the
#: skill, and a sub-goal goes before its parent, because goals.parent_id is ON
#: DELETE RESTRICT. The keyed memory history goes with MEMORY.md, because its
#: rows hold the entries' text. The memory review state row goes too, seeded
#: singleton and all: the state accessor must re-create it with
#: INSERT OR IGNORE (1, NULL, NULL) on read/reserve rather than assume the
#: row the migration seeded survives an erase. A fetched card picture's row
#: (``media``, task 626) points at nothing and holds the address's hash, so it
#: goes too. The workspace paths a tainted chat wrote (``tainted_files``, task
#: 322) point at nothing and name the owner's files, so they go too.
ERASE_TABLES: tuple[str, ...] = (
    "idea_pushes",
    "chrome_history",
    "chrome_history_consent",
    "secret_requests",
    "run_resumes",
    "skill_proposals",
    "skill_invocations",
    "skill_revisions",
    "saved_skills",
    "memory_changes",
    "memory_tombstones",
    "memory_review_state",
    "memory_review_days",
    "memory_reflection_failures",
    "memory_reflection_days",
    "memory_reflection_captures",
    "approvals",
    "permission_site_rules",
    "policy_challenges",
    "problem_report_admissions",
    "problem_reports",
    "run_events",
    "live_activities",
    "run_artifacts",
    "attachments",
    "mail_draft_replies",
    "mail_drafts",
    "mail_reply_mark",
    "message_drafts",
    "media",
    "messages",
    "runs",
    "conversations",
    "schedules",
    "goals",
    "turn_location_state",
    "feed_state",
    "tainted_files",
)
#: Every table the erase keeps, with the reason. A migration that adds a
#: table fails the classification test until the table is named here or in
#: ERASE_TABLES (review-386 finding 11).
KEPT_TABLES: dict[str, str] = {
    "idea_push_settings": "keep the chosen opt-out; clear the unanswered/response timestamps",
    "devices": "this Mac's own row keeps the app connected; paired rows are revoked and "
    "lose their name, tailnet login, proof key and push tokens",
    "permission_policy": "reset to Inherit in place, so its revision only grows",
    "scheduler_state": "the scheduler-wide hold, configuration and no owner text",
    "attachment_admissions": "upload rate-limit counters, no owner text",
    "push_preferences": "the owner's four push switches (task 334), the app's own settings, "
    "no owner text; a missing row means on",
    "keyed_migrations": "the applied keyed migration ids, no owner text; erasing them "
    "would run every keyed migration again",
    "vault_entries": "rows and Keychain items join the erase together, since deleting rows "
    "alone would orphan the passwords; reads begun before an erase are refused by generation",
    "vault_pending_ops": "the vault's cross-store intent journal (task 427): Keychain account ids "
    "and the put or delete intent, no values or owner text; the next start replays it so a "
    "crash never orphans a Keychain item",
}
#: The word either app asks the owner to type before an erase can run.
ERASE_CONFIRMATION = "erase"
#: The target and purpose a paired device signs for an erase.
ERASE_TARGET = "erase"
ERASE_PURPOSE = "erase"

# Never ask resets off with the choices (task 830): an erased install
# never wakes up not asking.
_POLICY_RESET = "UPDATE permission_policy SET revision = revision + 1, never_ask = 0, " + ", ".join(
    f"\"{category}\" = 'inherit'" for category in CATEGORIES
)


class EraseStoreMissing(RuntimeError):
    """The data dir holds no store, so this is not the directory to erase."""


@dataclass(frozen=True, slots=True)
class EraseResult:
    """What one erase removed; ``failed_paths`` are named to the owner.

    The ids are what the caller still owes outside the store: the revoked
    devices' open sessions, the erased chats' shell jobs and the erased
    schedules' hook secrets.
    """

    removed_rows: int
    removed_paths: int
    failed_paths: tuple[str, ...]
    revoked_devices: tuple[int, ...]
    conversation_ids: tuple[str, ...]
    schedule_ids: tuple[str, ...]

    @property
    def unpaired_devices(self) -> int:
        return len(self.revoked_devices)


@dataclass(frozen=True, slots=True)
class _ErasedRows:
    rows: int
    revoked: tuple[int, ...]
    conversations: tuple[str, ...]
    schedules: tuple[str, ...]


def confirms_erase(text: str) -> bool:
    """True only when the owner typed the confirmation word, in any case."""
    return text.strip().casefold() == ERASE_CONFIRMATION


def require_store(settings: Settings) -> None:
    """Refuse a data dir with no store instead of creating one."""
    if not settings.database_path.is_file():
        raise EraseStoreMissing(f"no store in {settings.data_dir}")


def consume_erase_proof(settings: Settings, proof: DeviceProof) -> None:
    """Check and spend a paired device's erase proof in its own transaction.

    Runs before any run is stopped, so a refused proof changes nothing
    (review-386 finding 6). Raises ``DeviceProofError``; a refused proof
    rolls back, so its challenge is not spent.
    """
    require_store(settings)
    with closing(connect(settings.database_path)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            verify_and_consume_proof(
                connection, proof, ERASE_TARGET, "none", "none", "none", ERASE_PURPOSE
            )
            connection.commit()
        except BaseException:
            connection.rollback()
            raise


def _ids(connection: sqlite3.Connection, query: str) -> tuple[str, ...]:
    return tuple(str(row[0]) for row in connection.execute(query))


def _revoke_paired_devices(connection: sqlite3.Connection, now: datetime) -> tuple[int, ...]:
    """Revoke every active paired device, pending ones included; return their ids.

    Every paired row, one revoked long ago included, loses its name, tailnet
    login, keys and push token; only the local row stays as it was.
    """
    active = tuple(
        int(row[0])
        for row in connection.execute(
            "SELECT id FROM devices WHERE kind = 'paired' AND revoked_at IS NULL ORDER BY id"
        )
    )
    _ = connection.execute(
        "UPDATE devices SET revoked_at = COALESCE(revoked_at, ?), name = '',"
        " name_set_by_owner = 0, tailscale_login = NULL, proof_public_key = NULL,"
        " push_token = NULL, push_environment = NULL,"
        " live_activity_start_token = NULL, live_activity_environment = NULL"
        " WHERE kind = 'paired'",
        (now.isoformat(),),
    )
    return active


def _delete_rows(connection: sqlite3.Connection) -> int:
    """Empty every table that holds the owner's data; return the row count."""
    removed = 0
    for table in ERASE_TABLES:
        if table == "goals":
            # parent_id is ON DELETE RESTRICT at every depth, so the links go
            # first and the whole tree then leaves in one statement (task 733).
            _ = connection.execute("UPDATE goals SET parent_id = NULL WHERE parent_id IS NOT NULL")
        removed += connection.execute(f"DELETE FROM {table}").rowcount
    return removed


def _erase_rows(database_path: Path) -> _ErasedRows:
    """Revoke, delete and reset in one transaction, under ``secure_delete``."""
    with closing(connect(database_path)) as connection:
        connection.execute("PRAGMA secure_delete = ON")
        connection.execute("BEGIN IMMEDIATE")
        try:
            revoked = _revoke_paired_devices(connection, datetime.now(UTC))
            chats = _ids(connection, "SELECT id FROM conversations ORDER BY id")
            schedules = _ids(connection, "SELECT id FROM schedules ORDER BY id")
            rows = _delete_rows(connection)
            connection.execute(
                "UPDATE idea_push_settings SET responded_at=NULL, unanswered_at=NULL WHERE id=1"
            )
            connection.execute(_POLICY_RESET)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    return _ErasedRows(rows, revoked, chats, schedules)


def _scrub_store(database_path: Path) -> tuple[str, ...]:
    """Leave no erased text in the store's files; name the store when that failed.

    The erase deletes under ``secure_delete``, so the pages it frees are
    zeroed; VACUUM rebuilds the file without the pages older deletes freed,
    and the WAL truncate drops the frames that still held the rows. The
    truncate is tried once without waiting: an open reader would otherwise
    hold it, and the whole erase, for minutes (review-386 findings 2, 10).
    """
    clean = True
    try:
        with closing(connect(database_path)) as connection:
            try:
                connection.execute("VACUUM")
            except sqlite3.OperationalError:
                logger.warning("erase_vacuum_busy")
                clean = False
            connection.execute("PRAGMA busy_timeout = 0")
            try:
                row = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            except sqlite3.OperationalError:
                row = None
            if row is None or row[0] != 0:
                logger.warning("erase_checkpoint_busy")
                clean = False
    except Exception:
        logger.exception("erase_scrub_failed")
        clean = False
    return () if clean else (database_path.name,)


def _erase_and_reseed(data_dir: Path, files: MemoryFiles) -> tuple[int, tuple[str, ...]]:
    """Remove the planned files, then seed the templates back; never raises."""
    try:
        removed, failed = erase_files(data_dir)
    except Exception:
        logger.exception("erase_files_failed")
        removed, failed = 0, (data_dir.name,)
    try:
        # The templates go back in, so the next run still starts from an identity,
        # a soul and a memory (review-423: IDENTITY.md holds the owner's words too).
        files.ensure_seeded()
    except Exception:
        logger.exception("erase_reseed_failed")
        failed += tuple(
            name
            for name in ("IDENTITY.md", "SOUL.md", "MEMORY.md")
            if not (data_dir / name).is_file()
        )
    return removed, failed


def _tell_committed(
    on_committed: Callable[[tuple[int, ...]], None] | None, revoked: tuple[int, ...]
) -> None:
    if on_committed is None:
        return
    try:
        on_committed(revoked)
    except Exception:
        logger.exception("erase_committed_callback_failed")


def erase_max(
    settings: Settings,
    held: Sequence[AbstractContextManager[object]] = (),
    on_committed: Callable[[tuple[int, ...]], None] | None = None,
) -> EraseResult:
    """Erase the named data dir; the caller has already checked the owner.

    Holds the memory write lock and every lock in ``held`` (the ideas
    store's) from the first row to the reseed, so no writer already in a
    worker thread lands old text between them, and advances the erase
    generation before letting go (review-386 finding 5). Blocking: call it
    off the event loop. ``on_committed`` gets the revoked device ids as soon
    as the rows are committed, before the scrub and the files, so a revoked
    phone loses its live connection then (recheck-386-r2, F1); it must not
    raise into the erase, so a failure there is only logged.
    """
    require_store(settings)
    files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
    with ExitStack() as stack:
        stack.enter_context(files.locked())
        for lock in held:
            stack.enter_context(lock)
        stack.enter_context(HEALTH_REPORT_LOCK)
        stack.callback(ERASE_GENERATION.advance)
        erased = _erase_rows(settings.database_path)
        _tell_committed(on_committed, erased.revoked)
        failed = _scrub_store(settings.database_path)
        removed_paths, missed = _erase_and_reseed(settings.data_dir, files)
    result = EraseResult(
        erased.rows,
        removed_paths,
        failed + missed,
        erased.revoked,
        erased.conversations,
        erased.schedules,
    )
    logger.info(
        "owner_erased",
        extra={
            "removed_rows": result.removed_rows,
            "removed_paths": result.removed_paths,
            "unpaired_devices": result.unpaired_devices,
            "failed_paths": list(result.failed_paths),
        },
    )
    return result
