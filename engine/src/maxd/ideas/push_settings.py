"""Live Ideas-only preference and its unanswered-push window (task 211)."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from maxd.ideas.delivery import local_now, utc_stamp
from maxd.store.db import connect_existing

DEFAULT_DAILY_IDEA_NOTIFICATIONS = False


@dataclass(frozen=True, slots=True)
class IdeaPushSettings:
    path: Path

    def enabled(self) -> bool:
        with closing(connect_existing(self.path)) as db:
            row = db.execute("SELECT enabled FROM idea_push_settings WHERE id=1").fetchone()
        return DEFAULT_DAILY_IDEA_NOTIFICATIONS if row is None or row[0] is None else bool(row[0])

    def set_enabled(self, enabled: bool, now: datetime) -> None:
        with closing(connect_existing(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT enabled FROM idea_push_settings WHERE id=1").fetchone()
            before = DEFAULT_DAILY_IDEA_NOTIFICATIONS if row is None or row[0] is None else row[0]
            db.execute(
                "INSERT INTO idea_push_settings(id, enabled, responded_at) VALUES (1, ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled,"
                " responded_at=COALESCE(excluded.responded_at, idea_push_settings.responded_at),"
                " unanswered_at=CASE WHEN excluded.responded_at IS NOT NULL THEN NULL"
                " ELSE idea_push_settings.unanswered_at END",
                (enabled, utc_stamp(now) if enabled and not before else None),
            )
            if not enabled:
                db.execute("DELETE FROM idea_pushes WHERE state='pending'")

    def responded(self, now: datetime) -> None:
        """A committed accept or dismiss re-arms; retrying the same time is harmless."""
        with closing(connect_existing(self.path)) as db, db:
            db.execute(
                "INSERT INTO idea_push_settings(id, responded_at) VALUES (1, ?)"
                " ON CONFLICT(id) DO UPDATE SET responded_at=excluded.responded_at,"
                " unanswered_at=NULL"
                " WHERE COALESCE(idea_push_settings.responded_at, '') < excluded.responded_at",
                (utc_stamp(now),),
            )

    def paused(self, now: datetime, zone: str) -> bool:
        current = local_now(now, zone)
        if current is None:
            return True
        with closing(connect_existing(self.path)) as db:
            row = db.execute("SELECT unanswered_at FROM idea_push_settings WHERE id=1").fetchone()
        if row is None or row[0] is None:
            return False
        first = local_now(datetime.fromisoformat(str(row[0])), zone)
        return first is not None and (current.date() - first.date()).days >= 14
