"""Run-level approval rows, split from ``approvals``: approval events,
the earlier-refusal rule, run expiry and Never ask resolution (task 830).

The owner's decision (docs/never-ask.md): while Never ask is on every ask
runs as Allow, but an owner Deny or an unanswered timeout earlier in a run
still refuses the rest of that run, on the card path and the cardless one.
"""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from maxd.approvals.types import (
    ApprovalCategory,
    ApprovalOpenRefusal,
    ApprovalRequested,
    ApprovalResolved,
    ApprovalStatus,
)
from maxd.providers.events import event_to_dict
from maxd.store.approval_rows import stored_categories
from maxd.store.db import connect
from maxd.store.policy import policy_blocks, policy_never_ask
from maxd.store.run_wake import notify_run_changed

type EarlierUnanswered = Literal["earlier_denied", "earlier_expired"]


def now_iso() -> str:
    """The timestamp approval rows and their events carry."""
    return datetime.now(UTC).isoformat()


def append_approval_event(
    db: sqlite3.Connection, run_id: str, event: ApprovalRequested | ApprovalResolved, now: str
) -> None:
    """Write one approval event into the run's event log, in ``db``'s transaction."""
    data = event_to_dict(event)
    db.execute(
        "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
        (run_id, data["type"], json.dumps(data), now),
    )


def expire_run_approvals(db: sqlite3.Connection, run_id: str, now: str) -> None:
    """Expire the run's pending cards, in ``db``'s transaction."""
    pending = cast(
        list[tuple[str]],
        db.execute(
            "UPDATE approvals SET status='expired', decided_at=?"
            " WHERE run_id=? AND status='pending' RETURNING id",
            (now, run_id),
        ).fetchall(),
    )
    for (approval_id,) in pending:
        append_approval_event(db, run_id, ApprovalResolved(approval_id, "expired"), now)


#: What stops a new card opening: one card at a time, and a denied or
#: timed-out risky action sticks for the rest of the run (task 424).
OPEN_BLOCKERS: tuple[ApprovalStatus, ...] = ("pending", "denied", "expired")
#: What stops a cardless Never ask action: the owner's earlier refusals.
UNANSWERED: tuple[ApprovalStatus, ...] = ("denied", "expired")


def earlier_refusal(
    db: sqlite3.Connection, run_id: str, statuses: tuple[ApprovalStatus, ...]
) -> ApprovalOpenRefusal | None:
    """Why nothing more may open or run in this run, from its latest card
    in ``statuses`` (Never ask included), or None."""
    marks = ",".join("?" for _ in statuses)
    row = cast(
        "tuple[ApprovalStatus] | None",
        db.execute(
            f"SELECT status FROM approvals WHERE run_id=? AND status IN ({marks})"
            " ORDER BY created_at DESC, id DESC LIMIT 1",
            (run_id, *statuses),
        ).fetchone(),
    )
    if row is None:
        return None
    match row[0]:
        case "pending":
            return "already_pending"
        case "denied":
            return "earlier_denied"
        case _:
            return "earlier_expired"


def earlier_unanswered(database_path: Path, run_id: str) -> EarlierUnanswered | None:
    """The owner's earlier Deny or an unanswered timeout in this run, or None.

    The cardless Never ask path checks this so the mode never runs an
    action around a refusal the owner already gave.
    """
    with closing(connect(database_path)) as db:
        refusal = earlier_refusal(db, run_id, UNANSWERED)
    match refusal:
        case "earlier_denied" | "earlier_expired":
            return refusal
        case _:
            return None


def resolve_pending_never_ask(database_path: Path) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Resolve pending cards as the mode allows.

    Unreadable or Blocked cards expire instead. Returns (allowed ids,
    expired ids); no rule or grant is created.
    """
    now = now_iso()
    allowed: list[str] = []
    expired: list[str] = []
    touched: set[str] = set()
    with closing(connect(database_path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if not policy_never_ask(db):
            return (), ()
        pending = cast(
            list[tuple[str, str, str, ApprovalCategory]],
            db.execute(
                "SELECT id, run_id, categories_json, category FROM approvals WHERE status='pending'"
            ).fetchall(),
        )
        for approval_id, run_id, categories_json, primary in pending:
            try:
                categories = stored_categories(primary, categories_json)
            except ValueError:
                categories = ()
            ok = bool(categories) and not policy_blocks(db, categories)
            status = "allowed" if ok else "expired"
            db.execute(
                "UPDATE approvals SET status=?, decided_at=?,"
                " decided_credential_kind=? WHERE id=? AND status='pending'",
                (status, now, "never_ask" if ok else None, approval_id),
            )
            append_approval_event(db, run_id, ApprovalResolved(approval_id, status), now)
            (allowed if ok else expired).append(approval_id)
            touched.add(run_id)
    for run_id in touched:
        notify_run_changed(database_path, run_id)
    return tuple(allowed), tuple(expired)
