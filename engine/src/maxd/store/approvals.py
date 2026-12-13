"""Approval rows and their SSE events change in the same SQLite transaction."""

import json
import sqlite3
from collections.abc import Sequence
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
    DecidedCredentialKind,
    categories_of,
)
from maxd.json_types import JsonObject
from maxd.providers.base import event_to_dict
from maxd.store.approval_credential import decision_credential
from maxd.store.conversation_text import display_title
from maxd.store.conversations import LEGACY_SCHEDULED_TITLE
from maxd.store.db import connect
from maxd.store.device_proof import DeviceProof
from maxd.store.run_wake import notify_run_changed

_COLUMNS = (
    "id, run_id, tool, category, categories_json, summary, status,"
    " created_at, decided_at, decided_by_device, decided_credential_kind"
)
#: The approval columns, in ``_COLUMNS`` order.
_ApprovalRow = tuple[
    str,
    str,
    str,
    ApprovalCategory,
    str,
    str,
    ApprovalStatus,
    str,
    str | None,
    int | None,
    DecidedCredentialKind | None,
]
#: A decided row plus its stored target, for the card presentation.
type _DecideRow = tuple[*_ApprovalRow, str]
#: One row of the list query, in select order: the approval columns, then
#: the run's conversation and schedule and the conversation's title and
#: first user message for its display title, then the stored target.
_ListRow = tuple[*_ApprovalRow, str, str | None, str | None, str | None, str]

_LIST = """
SELECT a.{columns},
       r.conversation_id, r.schedule_id, c.title,
       (SELECT text FROM messages WHERE conversation_id = r.conversation_id
        AND role = 'user' ORDER BY created_at ASC, id ASC LIMIT 1),
       a.target_json
FROM approvals a
JOIN runs r ON r.id = a.run_id
JOIN conversations c ON c.id = r.conversation_id
WHERE a.status IN ({placeholders})
ORDER BY a.created_at DESC, a.id DESC LIMIT ?
"""


def _presentation(tool: str, category: ApprovalCategory, target_json: str):
    try:
        target: object = json.loads(target_json)
    except ValueError:
        target = {}
    stored = cast(JsonObject, target) if isinstance(target, dict) else {}
    return presentation_from_stored(tool, category, stored)


def _categories(category: ApprovalCategory, categories_json: str) -> tuple[ApprovalCategory, ...]:
    """The stored category set; unknown or malformed fails closed."""
    try:
        raw: object = json.loads(categories_json)
    except ValueError as error:
        raise ValueError("Unknown approval categories.") from error
    return categories_of(raw, category)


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
        categories_json,
        summary,
        status,
        created_at,
        decided_at,
        decided_by_device,
        decided_credential_kind,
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
        decided_credential_kind=decided_credential_kind,
        categories=_categories(category, categories_json),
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

    def open(self, request: ApprovalRequest, approval_id: str | None = None) -> Approval | None:
        # A malformed set never becomes a card the owner could allow.
        categories = categories_of(list(request.categories), request.category)
        now = _now()
        # The broker passes the id it already registered its waiter
        # under, so the waiter exists before this row can be seen.
        key = approval_id or uuid4().hex
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Either mode may ask now: an explicit Ask applies in Full
            # Auto too, so only a running run is required.
            live = db.execute(
                "SELECT 1 FROM runs WHERE id=? AND status='running'",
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
                "(id, run_id, tool, category, categories_json, summary, target_json,"
                " status, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                (
                    key,
                    request.run_id,
                    request.tool,
                    request.category,
                    json.dumps(list(categories)),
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
                    categories=categories,
                    title_key=request.title_key,
                    title_args=request.title_args,
                    icon=request.icon,
                    details=request.details,
                ),
                now,
            )
        # The card is a run event: wake the run's SSE readers now, not
        # on their fallback poll.
        notify_run_changed(self.database_path, request.run_id)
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
            categories=categories,
            title_key=request.title_key,
            title_args=request.title_args,
            icon=request.icon,
            details=request.details,
        )

    def list(self, statuses: Sequence[ApprovalStatus], limit: int) -> list[Approval]:
        """The newest approvals in any of these statuses first, so a limit
        drops the oldest across them all.

        Each row carries its run's conversation and schedule, so the apps
        can say which chat or scheduled job it belongs to.
        """
        wanted = list(dict.fromkeys(statuses))
        if not wanted:
            return []
        placeholders = ", ".join("?" for _ in wanted)
        with closing(connect(self.database_path)) as db:
            rows = cast(
                list[_ListRow],
                db.execute(
                    _LIST.format(
                        columns=", a.".join(_COLUMNS.split(", ")),
                        placeholders=placeholders,
                    ),
                    (*wanted, limit),
                ).fetchall(),
            )
        return [_row_to_listed_approval(row) for row in rows]

    def decide(
        self,
        approval_id: str,
        allow: bool,
        device_id: int,
        proof: DeviceProof | None,
    ) -> Approval | None:
        """Decide one pending approval, proving an allow when the device can.

        ``decision_credential`` checks the credential (task 215); it,
        the challenge consumption and the decision share one BEGIN
        IMMEDIATE transaction, the row records which credential decided
        it, and a refusal writes nothing and raises ``DeviceProofError``
        or ``DeviceKeyRequiredError``. None when the approval is no
        longer pending, its run ended, or the device is gone.
        """
        status: ApprovalResolution = "allowed" if allow else "denied"
        now = _now()
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            kind = decision_credential(db, approval_id, allow, device_id, proof)
            if kind is None:
                return None
            row = cast(
                _DecideRow | None,
                db.execute(
                    "UPDATE approvals SET status=?, decided_at=?, decided_by_device=?,"
                    " decided_credential_kind=?"
                    " WHERE id=? AND status='pending'"
                    f" RETURNING {_COLUMNS}, target_json",
                    (status, now, device_id, kind, approval_id),
                ).fetchone(),
            )
            if row is None:
                return None
            presentation = _presentation(row[2], row[3], row[11])
            approval = Approval(
                row[0],
                row[1],
                row[2],
                row[3],
                row[5],
                row[6],
                row[7],
                row[8],
                row[9],
                decided_credential_kind=row[10],
                categories=_categories(row[3], row[4]),
                title_key=presentation.title_key,
                title_args=presentation.title_args,
                icon=presentation.icon,
                details=presentation.details,
            )
            _append(db, approval.run_id, ApprovalResolved(approval_id, status), now)
        notify_run_changed(self.database_path, approval.run_id)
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
        if row is not None:
            notify_run_changed(self.database_path, row[0])

    def expire_run(self, run_id: str) -> None:
        with closing(connect(self.database_path)) as db, db:
            expire_run_approvals(db, run_id, _now())
        notify_run_changed(self.database_path, run_id)

    def expire_category(self, category: ApprovalCategory) -> tuple[str, ...]:
        """Expire pending cards carrying ``category``; return their ids.

        A card whose stored set is unreadable expires too: a new Block
        must never leave a card the owner could still allow.
        """
        now = _now()
        expired: list[str] = []
        touched: set[str] = set()
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = cast(
                list[tuple[str, str, str, ApprovalCategory]],
                db.execute(
                    "SELECT id, run_id, categories_json, category FROM approvals"
                    " WHERE status='pending'"
                ).fetchall(),
            )
            for approval_id, run_id, categories_json, primary in pending:
                try:
                    carries = category in _categories(primary, categories_json)
                except ValueError:
                    carries = True
                if not carries:
                    continue
                db.execute(
                    "UPDATE approvals SET status='expired', decided_at=?"
                    " WHERE id=? AND status='pending'",
                    (now, approval_id),
                )
                _append(db, run_id, ApprovalResolved(approval_id, "expired"), now)
                expired.append(approval_id)
                touched.add(run_id)
        for run_id in touched:
            notify_run_changed(self.database_path, run_id)
        return tuple(expired)

    def is_running(self, run_id: str) -> bool:
        with closing(connect(self.database_path)) as db:
            return (
                db.execute(
                    "SELECT 1 FROM runs WHERE id=? AND status='running'", (run_id,)
                ).fetchone()
                is not None
            )
