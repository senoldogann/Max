"""Repair unstarted scheduled retry claims that older versions admitted."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from maxd.providers.base import Error
from maxd.providers.events import event_to_dict
from maxd.run_summary import write_run_summary
from maxd.store.db import connect
from maxd.store.run_reply import insert_terminal_event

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


def scheduled_retry_origin(path: Path, run_id: str) -> str | None:
    """The provenance of an automatic retry, never that of manual Resume."""
    with closing(connect(path)) as db:
        row = db.execute(
            "SELECT original_run_id FROM run_resumes"
            " WHERE new_run_id = ? AND kind = 'scheduled_retry'",
            (run_id,),
        ).fetchone()
    return str(row[0]) if row is not None else None


STALE_RETRY_ERROR = Error("interrupted", "Scheduled retry skipped because the chat moved on.")


def end_stale_retry_at_claim(db: sqlite3.Connection, run_id: str) -> str | None:
    """Spend a superseded automatic retry inside its chat claim transaction."""
    spent = db.execute(
        "UPDATE run_resumes AS retry SET skipped = 'chat_moved_on'"
        " WHERE new_run_id = ? AND kind = 'scheduled_retry' AND skipped IS NULL"
        " AND EXISTS (SELECT 1 FROM runs original JOIN runs later"
        " ON later.conversation_id = original.conversation_id"
        " WHERE original.id = retry.original_run_id AND later.rowid > original.rowid"
        " AND later.id <> retry.new_run_id)",
        (run_id,),
    ).rowcount
    if spent != 1:
        return None
    stamp = datetime.now(UTC).isoformat()
    db.execute(
        "UPDATE runs SET status = 'error', chat_started = 0, finished_at = ? WHERE id = ?",
        (stamp, run_id),
    )
    insert_terminal_event(db, run_id, event_to_dict(STALE_RETRY_ERROR), stamp)
    write_run_summary(db, run_id, "", STALE_RETRY_ERROR.message)
    return stamp
