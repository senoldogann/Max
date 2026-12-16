"""Repair unstarted scheduled retry claims that older versions admitted."""

import sqlite3
from contextlib import closing
from pathlib import Path

from maxd.store.db import connect

# Only a stopped automatic attempt with no replacement is manually adoptable.
OWNER_STOPPED_RETRY = (
    "kind = 'scheduled_retry' AND skipped IS 'owner_stopped' AND new_run_id IS NULL"
)

_EXPIRED_HOLD_RETRY = (
    "kind = 'scheduled_retry' AND new_run_id IS NULL AND skipped IS NULL"
    " AND (SELECT json_extract(e.data, '$.code') FROM run_events e"
    " WHERE e.run_id = run_resumes.original_run_id AND e.type = 'error'"
    " ORDER BY e.id DESC LIMIT 1) = 'owner_hold_expired'"
)
_RELEASE_EXPIRY = "DELETE FROM run_resumes WHERE " + _EXPIRED_HOLD_RETRY


def release_hold_expiry_retries(path: Path) -> None:
    """At startup, restore manual Resume for holds previously queued to retry."""
    with closing(connect(path)) as db, db:
        # The common case is read-only. Recheck the same condition in the write.
        if db.execute(
            "SELECT EXISTS (SELECT 1 FROM run_resumes WHERE " + _EXPIRED_HOLD_RETRY + ")"
        ).fetchone()[0]:
            db.execute(_RELEASE_EXPIRY)


def release_hold_expiry_retry(db: sqlite3.Connection, run_id: str) -> bool:
    """Inside the retry creation transaction, refuse any surviving old claim."""
    return db.execute(_RELEASE_EXPIRY + " AND original_run_id = ?", (run_id,)).rowcount == 1
