"""Erase Max's data from one data dir and unpair every paired device.

The erase is the owner's own action: the Mac confirms it with the word it
types, a paired device adds a signed device proof on top (``docs/privacy.md``).
It removes the store's rows, the files a run wrote, the browser profile and
the backups, reseeds SOUL.md and MEMORY.md from the shipped templates, and
revokes every paired device in one transaction. The app's own settings and
this Mac's local credential stay, so Max keeps running and the Mac app stays
connected.

The data dir is always passed in explicitly; there is no default, so a test
or a script can only ever erase the directory it names.
"""

import logging
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from maxd.memory.files import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.private_data import remove_stale_system_prompt_files
from maxd.settings import Settings
from maxd.store.db import connect
from maxd.store.device_proof import DeviceProof, verify_and_consume_proof
from maxd.store.memory_blanking import checkpoint
from maxd.store.tokens import Device

logger = logging.getLogger(__name__)

#: Deleted in this order, so every foreign key is already gone: a row that
#: points at a run, a message or a conversation goes before it (secret_requests,
#: run_resumes, skill proposals and invocations and run_events at their run,
#: attachments at its message and its chat), a skill's revisions go before the
#: skill, and a sub-goal goes before its parent, because goals.parent_id is ON
#: DELETE RESTRICT. The keyed memory history goes with MEMORY.md, because its
#: rows hold the entries' text.
ERASE_TABLES: tuple[str, ...] = (
    "secret_requests",
    "run_resumes",
    "skill_proposals",
    "skill_invocations",
    "skill_revisions",
    "saved_skills",
    "memory_changes",
    "memory_tombstones",
    "approvals",
    "policy_challenges",
    "problem_report_admissions",
    "problem_reports",
    "run_events",
    "attachments",
    "messages",
    "runs",
    "conversations",
    "schedules",
    "goals",
)
#: What a run, the ideas store, the reports, an update and the installer leave
#: in the data dir. A ``*`` entry removes every match.
ERASE_PATHS: tuple[str, ...] = (
    "ideas.json",
    "memory-backups",
    "reports",
    "backups",
    "chrome-profile",
    "attachments",
    "runs",
    "workspace",
    "browser-actions",
    "browser-tabs.json",
    "database-replaced-*",
    "SOUL.md",
    "MEMORY.md",
    # Temp copies a crashed atomic write left beside SOUL.md, MEMORY.md and
    # ideas.json; settings.json's own temp copy stays with the settings.
    ".SOUL.md.*.tmp",
    ".MEMORY.md.*.tmp",
    ".ideas-*.tmp",
)
#: The word either app asks the owner to type before an erase can run.
ERASE_CONFIRMATION = "erase"
#: The target and purpose a paired device signs for an erase.
ERASE_TARGET = "erase"
ERASE_PURPOSE = "erase"

_POLICY_RESET = """
UPDATE permission_policy SET
    revision = revision + 1,
    "web_browsing" = 'inherit',
    "desktop_control" = 'inherit',
    "memory" = 'inherit',
    "payment" = 'inherit',
    "send" = 'inherit',
    "delete" = 'inherit',
    "system_settings" = 'inherit'
"""


class EraseProofRequired(RuntimeError):
    """A paired device asked to erase without a valid device proof."""


class EraseStoreMissing(RuntimeError):
    """The data dir holds no store, so this is not the directory to erase."""


@dataclass(frozen=True, slots=True)
class EraseResult:
    """What one erase removed; ``failed_paths`` are named to the owner."""

    removed_rows: int
    removed_paths: int
    unpaired_devices: int
    failed_paths: tuple[str, ...]


def confirms_erase(text: str) -> bool:
    """True only when the owner typed the confirmation word, in any case."""
    return text.strip().casefold() == ERASE_CONFIRMATION


def _revoke_paired_devices(connection: sqlite3.Connection, now: datetime) -> int:
    """Revoke every paired device, pending ones included, and drop its keys."""
    cursor = connection.execute(
        "UPDATE devices SET revoked_at = ?, proof_public_key = NULL,"
        " push_token = NULL, push_environment = NULL WHERE kind = 'paired'",
        (now.isoformat(),),
    )
    return cursor.rowcount


def _delete_rows(connection: sqlite3.Connection) -> int:
    """Empty every table that holds the owner's data; return the row count."""
    removed = 0
    for table in ERASE_TABLES:
        if table == "goals":
            # A parent goal is RESTRICTed by its sub-goals, so they go first.
            removed += connection.execute("DELETE FROM goals WHERE parent_id IS NOT NULL").rowcount
        removed += connection.execute(f"DELETE FROM {table}").rowcount
    return removed


def _scrub_store(connection: sqlite3.Connection) -> None:
    """Leave no erased text in the store's files.

    The erase deletes under ``secure_delete``, so the pages it frees are
    zeroed; VACUUM rebuilds the file without the pages older deletes freed,
    and the WAL truncate drops the frames that still held the rows. A busy
    store is logged, not failed: the rows are already gone.
    """
    try:
        connection.execute("VACUUM")
    except sqlite3.OperationalError:
        logger.warning("erase_vacuum_busy")
    checkpoint(connection)


def _remove_tree(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink()
        return
    shutil.rmtree(path)


def _erase_path(data_dir: Path, name: str) -> bool:
    """Remove one planned path; False when it could not be removed."""
    path = data_dir / name
    if not path.exists() and not path.is_symlink():
        return True
    try:
        _remove_tree(path)
    except OSError:
        logger.warning("erase_path_failed", extra={"path": str(path)})
        return False
    return True


def _erase_pattern(data_dir: Path, pattern: str) -> tuple[int, tuple[str, ...]]:
    """Remove one planned path, or every match of a ``*`` pattern."""
    if "*" not in pattern:
        return (1, ()) if _erase_path(data_dir, pattern) else (0, (pattern,))
    matches = sorted(data_dir.glob(pattern))
    failed = tuple(
        match.name
        for match in matches
        if not _erase_path(data_dir, match.relative_to(data_dir).as_posix())
    )
    return len(matches) - len(failed), failed


def erase_files(data_dir: Path) -> tuple[int, tuple[str, ...]]:
    """Remove every planned path and every stale system prompt; report failures."""
    removed = 0
    failed: tuple[str, ...] = ()
    for pattern in ERASE_PATHS:
        taken, missed = _erase_pattern(data_dir, pattern)
        removed += taken
        failed += missed
    removed += remove_stale_system_prompt_files(data_dir)
    return removed, failed


def erase_max(settings: Settings, device: Device, proof: DeviceProof | None) -> EraseResult:
    """Erase the named data dir; a paired device must carry a signed proof."""
    if not settings.database_path.is_file():
        raise EraseStoreMissing(f"no store in {settings.data_dir}")
    now = datetime.now(UTC)
    with closing(connect(settings.database_path)) as connection:
        connection.execute("PRAGMA secure_delete = ON")
        connection.execute("BEGIN IMMEDIATE")
        try:
            if device.kind == "paired":
                if proof is None:
                    raise EraseProofRequired("a paired device needs a proof to erase")
                verify_and_consume_proof(
                    connection, proof, ERASE_TARGET, "none", "none", "none", ERASE_PURPOSE
                )
            unpaired = _revoke_paired_devices(connection, now)
            rows = _delete_rows(connection)
            connection.execute(_POLICY_RESET)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        _scrub_store(connection)
    removed_paths, failed_paths = erase_files(settings.data_dir)
    # The templates go back in, so the next run still starts from a soul and a memory.
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    logger.info(
        "owner_erased",
        extra={
            "removed_rows": rows,
            "removed_paths": removed_paths,
            "unpaired_devices": unpaired,
            "failed_paths": list(failed_paths),
        },
    )
    return EraseResult(rows, removed_paths, unpaired, failed_paths)
