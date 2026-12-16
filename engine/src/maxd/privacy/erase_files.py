"""The files an owner erase removes from the data dir.

The Mac app is not sandboxed, so ``~/Library/Application Support/Max`` is
both maxd's data dir and the app's own folder: what the app keeps there is
the owner's data too, and goes with the erase (review-386 finding 3).
"""

import logging
import shutil
from pathlib import Path

from maxd.diagnostics.download_files import BUNDLE_DIRECTORY
from maxd.nightly_health import HEALTH_REPORT_DIR
from maxd.private_data import remove_stale_system_prompt_files

logger = logging.getLogger(__name__)

#: What a run, the ideas store, the reports, an update, the installer and the
#: Mac app leave in the data dir. A ``*`` entry removes every match.
ERASE_PATHS: tuple[str, ...] = (
    "ideas.json",
    "memory-backups",
    "reports",
    HEALTH_REPORT_DIR,
    BUNDLE_DIRECTORY,
    "backups",
    "chrome-profile",
    "attachments",
    # Fetched card pictures, one file per ``media`` row (task 626).
    "artifacts",
    "runs",
    "workspace",
    "browser-actions",
    "browser-tabs.json",
    "database-replaced-*",
    "IDENTITY.md",
    "SOUL.md",
    "MEMORY.md",
    # Temp copies a crashed atomic write left beside IDENTITY.md, SOUL.md,
    # MEMORY.md and ideas.json; settings.json's own temp copy stays with the settings.
    ".IDENTITY.md.*.tmp",
    ".SOUL.md.*.tmp",
    ".MEMORY.md.*.tmp",
    ".ideas-*.tmp",  # Includes the optional idea emoji cache on new engines.
    # The Mac app's unsent messages, text recovered from a deleted chat
    # included (ChatCacheStore.swift, PendingChatStore).
    "PendingChat",
    # The Mac app's answers typed on notifications and not delivered yet
    # (NotificationReplyStore.swift, task 733).
    "NotificationReplies",
    # Undelivered problem reports and their screenshots (ReportOutbox.swift).
    "ReportOutbox",
    # Whole store copies a crashed update or restore leaves until the
    # installer's next run (EngineDatabaseBackup.swift, EngineDatabaseRestore.swift).
    ".max-db-backup-*",
    ".max-db-restore-*",
)


def _remove_tree(path: Path) -> None:
    if path.is_symlink() or not path.is_dir():
        path.unlink()
        return
    shutil.rmtree(path)


def _erase_path(data_dir: Path, name: str) -> bool | None:
    """Remove one planned path: True when removed, False when it could not
    be, None when there was nothing to remove."""
    path = data_dir / name
    if not path.exists() and not path.is_symlink():
        return None
    try:
        _remove_tree(path)
    except OSError:
        logger.warning("erase_path_failed", extra={"path": str(path)})
        return False
    return True


def _erase_pattern(data_dir: Path, pattern: str) -> tuple[int, tuple[str, ...]]:
    """Remove one planned path, or every match of a ``*`` pattern."""
    names = (
        [match.relative_to(data_dir).as_posix() for match in sorted(data_dir.glob(pattern))]
        if "*" in pattern
        else [pattern]
    )
    removed = 0
    failed: list[str] = []
    for name in names:
        outcome = _erase_path(data_dir, name)
        if outcome is False:
            failed.append(name)
        elif outcome:
            removed += 1
    return removed, tuple(failed)


def erase_files(data_dir: Path) -> tuple[int, tuple[str, ...]]:
    """Remove every planned path that exists and every stale system prompt;
    return how many went and the names that could not be removed."""
    removed = 0
    failed: tuple[str, ...] = ()
    for pattern in ERASE_PATHS:
        taken, missed = _erase_pattern(data_dir, pattern)
        removed += taken
        failed += missed
    removed += remove_stale_system_prompt_files(data_dir)
    return removed, failed
