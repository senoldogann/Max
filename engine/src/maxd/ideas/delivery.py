"""Reserve automatic idea pushes once per Mac civil day, before sending."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from maxd.ideas.store import IdeaStore
from maxd.store.db import connect_existing

type Outcome = Literal["accepted", "failed", "unknown"]


def local_now(now: datetime, zone: str) -> datetime | None:
    try:
        return now.astimezone(ZoneInfo(zone))
    except (ValueError, ZoneInfoNotFoundError):
        return None


def delivery_day(now: datetime, zone: str) -> str | None:
    """A claim at 09:00 or later uses today's Mac date, even after a zone change."""
    local = local_now(now, zone)
    return local.date().isoformat() if local is not None and 9 <= local.hour < 22 else None


@dataclass(frozen=True, slots=True)
class IdeaDelivery:
    path: Path

    def stage(self, idea_ids: tuple[str, ...], now: datetime) -> None:
        """Write before idea-file replace; an uncommitted idea can never claim."""
        with closing(connect_existing(self.path)) as db, db:
            db.execute(
                "INSERT INTO idea_pushes(idea_id, idea_ids, kind, admitted_at, state, reason)"
                " VALUES (?, ?, 'idea', ?, 'pending', 'new') ON CONFLICT(idea_id) DO NOTHING",
                (idea_ids[0], json.dumps(idea_ids), utc_stamp(now)),
            )

    def claim(self, ideas: IdeaStore, now: datetime, zone: str, apns_available: bool) -> str | None:
        """Check the real store and commit a day reservation in one locked step.

        A crash after claim keeps the date spent, even with no provider result.
        """
        return self.claim_if_ready(ideas, now, zone, apns_available, lambda: True)

    def claim_if_ready(
        self, ideas: IdeaStore, now: datetime, zone: str, apns_available: bool,
        ready: Callable[[], bool],
    ) -> str | None:  # fmt: skip
        day = delivery_day(now, zone)
        with ideas.locked(), closing(connect_existing(self.path)) as db, db:
            if not ready():
                return None
            db.execute("BEGIN IMMEDIATE")
            # Bound diagnostics, retaining claimed civil dates across travel and restart.
            db.execute(
                "DELETE FROM idea_pushes WHERE state != 'pending' AND admitted_at < ?",
                ((now.astimezone(UTC) - timedelta(days=60)).isoformat(),),
            )
            if not apns_available:
                _mark_pending(db, "skipped", "apns_off")
                return None
            if day is None:
                reason = "zone_unavailable" if local_now(now, zone) is None else "quiet_hours"
                _mark_pending(db, "pending", reason)
                return None
            return _reserve(db, day, utc_stamp(now), {idea.id for idea in ideas.list_open()})

    def remains_open(self, ideas: IdeaStore, idea_id: str) -> bool:
        """Check the reserved batch again before the external send."""
        with ideas.locked(), closing(connect_existing(self.path)) as db:
            row = db.execute(
                "SELECT idea_ids FROM idea_pushes WHERE idea_id=? AND delivery_day IS NOT NULL",
                (idea_id,),
            ).fetchone()
            if row is None:
                return False
            admitted = set(json.loads(row[0]))
            return any(idea.id in admitted for idea in ideas.list_open())

    def record(
        self, idea_id: str, outcome: Outcome, apns_status: int | None, now: datetime
    ) -> None:
        """Record a bounded provider result, never an alert, token or response body."""
        accepted_at = utc_stamp(now) if outcome == "accepted" else None
        with closing(connect_existing(self.path)) as db, db:
            changed = db.execute(
                "UPDATE idea_pushes SET state=?, apns_status=?, reason=?, accepted_at=?"
                " WHERE idea_id=? AND state='sending' RETURNING claimed_at",
                (outcome, apns_status, outcome, accepted_at, idea_id),
            ).fetchone()
            if accepted_at is not None and changed is not None and changed[0] is not None:
                db.execute(
                    "INSERT INTO idea_push_settings(id, unanswered_at) VALUES (1, ?)"
                    " ON CONFLICT(id) DO UPDATE SET unanswered_at=MIN(excluded.unanswered_at,"
                    " COALESCE(idea_push_settings.unanswered_at, excluded.unanswered_at))"
                    " WHERE COALESCE(idea_push_settings.responded_at, '') < ?",
                    (accepted_at, changed[0]),
                )


def _mark_pending(db: sqlite3.Connection, state: str, reason: str) -> None:
    db.execute(
        "UPDATE idea_pushes SET state=?, reason=? WHERE state='pending' AND reason!=?",
        (state, reason, reason),
    )


def _reserve(db: sqlite3.Connection, day: str, now: str, open_ids: set[str]) -> str | None:
    rows = db.execute(
        "SELECT idea_id, EXISTS (SELECT 1 FROM json_each(idea_pushes.idea_ids) AS admitted"
        " WHERE admitted.value IN (SELECT value FROM json_each(?))) FROM idea_pushes"
        " WHERE state='pending' ORDER BY admitted_at, idea_id",
        (json.dumps(sorted(open_ids)),),
    ).fetchall()
    for idea_id, still_open in rows:
        if not still_open:
            db.execute(
                "UPDATE idea_pushes SET state='skipped', reason='idea_gone' WHERE idea_id=?",
                (idea_id,),
            )
    candidate = next((str(idea_id) for idea_id, still_open in rows if still_open), None)
    if candidate is None:
        return None
    if db.execute("SELECT 1 FROM idea_pushes WHERE delivery_day=?", (day,)).fetchone() is not None:
        _mark_pending(db, "skipped", "daily_limit")
        return None
    db.execute(
        "UPDATE idea_pushes SET delivery_day=?, state='sending', reason='claimed', claimed_at=?"
        " WHERE idea_id=?",
        (day, now, candidate),
    )
    _mark_pending(db, "skipped", "daily_limit")
    return candidate


def utc_stamp(now: datetime) -> str:
    return now.astimezone(UTC).isoformat(timespec="microseconds")
