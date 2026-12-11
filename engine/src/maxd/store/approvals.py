"""Approval rows and their SSE events change in the same SQLite transaction."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.approvals.presentation import presentation_from_stored
from maxd.approvals.types import (
    Approval,
    ApprovalCategory,
    ApprovalRequest,
    ApprovalRequested,
    ApprovalResolution,
    ApprovalResolved,
    ApprovalStatus,
)
from maxd.json_types import JsonObject
from maxd.providers.base import event_to_dict
from maxd.store.conversation_text import display_title
from maxd.store.conversations import LEGACY_SCHEDULED_TITLE
from maxd.store.db import connect

_COLUMNS = "id, run_id, tool, category, summary, status, created_at, decided_at, decided_by_device"
type _Row = tuple[str, str, str, ApprovalCategory, str, ApprovalStatus, str, str | None, int | None]
#: A decided row plus its stored target, for the card presentation.
type _DecideRow = tuple[
    str, str, str, ApprovalCategory, str, ApprovalStatus, str, str | None, int | None, str
]

#: One row of the list query, in select order: the approval columns, then
#: the run's conversation and schedule and the conversation's title and
#: first user message for its display title.
_ListRow = tuple[
    str,
    str,
    str,
    ApprovalCategory,
    str,
    ApprovalStatus,
    str,
    str | None,
    int | None,
    str,
    str | None,
    str | None,
    str | None,
    str,
]

_LIST = f"""
SELECT a.{", a.".join(_COLUMNS.split(", "))},
       r.conversation_id, r.schedule_id, c.title,
       (SELECT text FROM messages WHERE conversation_id = r.conversation_id
        AND role = 'user' ORDER BY created_at ASC, id ASC LIMIT 1),
       a.target_json
FROM approvals a
JOIN runs r ON r.id = a.run_id
JOIN conversations c ON c.id = r.conversation_id
WHERE a.status = ?
ORDER BY a.created_at DESC, a.id DESC LIMIT ?
"""


def _presentation(tool: str, category: ApprovalCategory, target_json: str):
    try:
        target: object = json.loads(target_json)
    except ValueError:
        target = {}
    stored = cast(JsonObject, target) if isinstance(target, dict) else {}
    return presentation_from_stored(tool, category, stored)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _source_title(
    title: str | None, schedule_id: str | None, first_user_text: str | None
) -> str | None:
    """The display title of an approval's conversation.

    A scheduled run's conversation shows the schedule's prompt. The
    legacy ``Scheduled work`` a scheduled conversation used to carry
    reads as no title, as in the conversation list.
    """
    stored = None if schedule_id is not None and title == LEGACY_SCHEDULED_TITLE else title
    return display_title(stored, first_user_text)


def _row_to_listed_approval(row: _ListRow) -> Approval:
    (
        approval_id,
        run_id,
        tool,
        category,
        summary,
        status,
        created_at,
        decided_at,
        decided_by_device,
        conversation_id,
        schedule_id,
        title,
        first_user_text,
        target_json,
    ) = row
    presentation = _presentation(tool, category, target_json)
    return Approval(
        approval_id,
        run_id,
        tool,
        category,
        summary,
        status,
        created_at,
        decided_at,
        decided_by_device,
        conversation_id=conversation_id,
        conversation_title=_source_title(title, schedule_id, first_user_text),
        schedule_id=schedule_id,
        title_key=presentation.title_key,
        title_args=presentation.title_args,
        icon=presentation.icon,
        details=presentation.details,
    )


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
                "SELECT 1 FROM runs WHERE id=? AND status='running' AND approval_mode='ask_risky'",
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
                db,
                request.run_id,
                ApprovalRequested(
                    key,
                    request.category,
                    request.summary,
                    title_key=request.title_key,
                    title_args=request.title_args,
                    icon=request.icon,
                    details=request.details,
                ),
                now,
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
            title_key=request.title_key,
            title_args=request.title_args,
            icon=request.icon,
            details=request.details,
        )

    def list(self, status: ApprovalStatus, limit: int) -> list[Approval]:
        """The newest approvals with this status first, so a limit drops the oldest.

        Each row carries its run's conversation and schedule, so the apps
        can say which chat or scheduled job it belongs to.
        """
        with closing(connect(self.database_path)) as db:
            rows = cast(
                list[_ListRow],
                db.execute(_LIST, (status, limit)).fetchall(),
            )
        return [_row_to_listed_approval(row) for row in rows]

    def decide(self, approval_id: str, allow: bool, device_id: int) -> Approval | None:
        status: ApprovalResolution = "allowed" if allow else "denied"
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            row = cast(
                _DecideRow | None,
                db.execute(
                    "UPDATE approvals SET status=?, decided_at=?, decided_by_device=?"
                    " WHERE id=? AND status='pending'"
                    " AND EXISTS (SELECT 1 FROM runs"
                    " WHERE id=approvals.run_id AND status='running')"
                    " AND EXISTS (SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL)"
                    f" RETURNING {_COLUMNS}, target_json",
                    (status, now, device_id, approval_id, device_id),
                ).fetchone(),
            )
            if row is None:
                return None
            presentation = _presentation(row[2], row[3], row[9])
            approval = Approval(
                *row[:9],
                title_key=presentation.title_key,
                title_args=presentation.title_args,
                icon=presentation.icon,
                details=presentation.details,
            )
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
