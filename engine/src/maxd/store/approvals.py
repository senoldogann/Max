"""Approval rows and their SSE events change in the same SQLite transaction."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.approvals.types import (
    Approval,
    ApprovalCategory,
    ApprovalRequest,
    ApprovalRequested,
    ApprovalResolution,
    ApprovalResolved,
    ApprovalStatus,
)
from maxd.providers.base import event_to_dict
from maxd.store.db import connect

_COLUMNS = "id, run_id, tool, category, summary, status, created_at, decided_at, decided_by_device"
type _Row = tuple[str, str, str, ApprovalCategory, str, ApprovalStatus, str, str | None, int | None]


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _append(
    db: sqlite3.Connection, run_id: str, event: ApprovalRequested | ApprovalResolved, now: str
) -> None:
    data = event_to_dict(event)
    db.execute(
        "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
        (run_id, data["type"], json.dumps(data), now),
    )


def expire_run_approvals(db: sqlite3.Connection, run_id: str, now: str) -> None:
    pending = cast(
        list[tuple[str]],
        db.execute(
            "UPDATE approvals SET status='expired', decided_at=?"
            " WHERE run_id=? AND status='pending' RETURNING id",
            (now, run_id),
        ).fetchall(),
    )
    for (approval_id,) in pending:
        _append(db, run_id, ApprovalResolved(approval_id, "expired"), now)


@dataclass(frozen=True, slots=True)
class ApprovalStore:
    database_path: Path

    def open(self, request: ApprovalRequest) -> Approval | None:
        now = _now()
        key = uuid4().hex
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            live = db.execute(
                "SELECT 1 FROM runs WHERE id=? AND status='running'"
                " AND approval_mode='ask_risky' AND schedule_id IS NULL",
                (request.run_id,),
            ).fetchone()
            # One at a time; a denied or timed-out risky action sticks for this run.
            blocked = db.execute(
                "SELECT 1 FROM approvals WHERE run_id=?"
                " AND status IN ('pending','denied','expired')",
                (request.run_id,),
            ).fetchone()
            if live is None or blocked is not None:
                return None
            db.execute(
                "INSERT INTO approvals "
                "(id, run_id, tool, category, summary, target_json, status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (
                    key,
                    request.run_id,
                    request.tool,
                    request.category,
                    request.summary,
                    json.dumps(request.target),
                    now,
                ),
            )
            _append(
                db, request.run_id, ApprovalRequested(key, request.category, request.summary), now
            )
        return Approval(
            key,
            request.run_id,
            request.tool,
            request.category,
            request.summary,
            "pending",
            now,
            None,
            None,
        )

    def list(self, status: ApprovalStatus, limit: int) -> list[Approval]:
        """The newest approvals with this status first, so a limit drops the oldest."""
        with closing(connect(self.database_path)) as db:
            rows = cast(
                list[_Row],
                db.execute(
                    f"SELECT {_COLUMNS} FROM approvals WHERE status=?"
                    " ORDER BY created_at DESC, id DESC LIMIT ?",
                    (status, limit),
                ).fetchall(),
            )
        return [Approval(*row) for row in rows]

    def decide(self, approval_id: str, allow: bool, device_id: int) -> Approval | None:
        status: ApprovalResolution = "allowed" if allow else "denied"
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            row = cast(
                _Row | None,
                db.execute(
                    "UPDATE approvals SET status=?, decided_at=?, decided_by_device=?"
                    " WHERE id=? AND status='pending'"
                    " AND EXISTS (SELECT 1 FROM runs"
                    " WHERE id=approvals.run_id AND status='running')"
                    " AND EXISTS (SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL)"
                    f" RETURNING {_COLUMNS}",
                    (status, now, device_id, approval_id, device_id),
                ).fetchone(),
            )
            if row is None:
                return None
            approval = Approval(*row)
            _append(db, approval.run_id, ApprovalResolved(approval_id, status), now)
            return approval

    def expire(self, approval_id: str) -> None:
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            row = cast(
                tuple[str] | None,
                db.execute(
                    "UPDATE approvals SET status='expired', decided_at=?"
                    " WHERE id=? AND status='pending' RETURNING run_id",
                    (now, approval_id),
                ).fetchone(),
            )
            if row is not None:
                _append(db, row[0], ApprovalResolved(approval_id, "expired"), now)

    def expire_run(self, run_id: str) -> None:
        with closing(connect(self.database_path)) as db, db:
            expire_run_approvals(db, run_id, _now())

    def is_running(self, run_id: str) -> bool:
        with closing(connect(self.database_path)) as db:
            return (
                db.execute(
                    "SELECT 1 FROM runs WHERE id=? AND status='running'", (run_id,)
                ).fetchone()
                is not None
            )
