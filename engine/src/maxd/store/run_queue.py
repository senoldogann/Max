"""Atomically record a user message and the ordinary run that answers it."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.schedules.due import DueSlot
from maxd.schedules.models import ApprovalMode
from maxd.store.db import connect
from maxd.store.goals import schedule_from_row
from maxd.store.runs import Run


@dataclass(frozen=True, slots=True)
class MessageRun:
    conversation_id: str | None
    text: str
    provider: str
    approval_mode: ApprovalMode
    due: DueSlot | None


def enqueue(path: Path, message: MessageRun) -> Run | None:
    """Reserve a schedule slot and its chat, prompt and run in the same commit.

    A scheduled run gets a separate chat so old occurrences do not become
    instructions in the next one. The chat has no stored title: the list
    shows the schedule's prompt as its display title, and the apps show
    their own localized fallback when there is no prompt left. Return None
    if the target chat vanished or another writer changed/claimed the
    schedule after the scheduler read it.
    """
    stamp = datetime.now(UTC).isoformat()
    due = message.due
    schedule_id = due.schedule.id if due else None
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if due is not None:
            conversation_id = _claim_schedule(db, due, stamp, message.approval_mode)
            mode = message.approval_mode
        else:
            conversation_id = message.conversation_id
            mode = _conversation_mode(db, conversation_id)
        if conversation_id is None or mode is None:
            return None
        run = _insert_message_and_run(db, message, conversation_id, mode, schedule_id, stamp)
    return run


def _claim_schedule(
    db: sqlite3.Connection, due: DueSlot, stamp: str, mode: ApprovalMode
) -> str | None:
    """Claim the due slot and open its chat; None when the schedule moved on."""
    db.row_factory = sqlite3.Row
    current = schedule_from_row(
        db.execute("SELECT * FROM schedules WHERE id=?", (due.schedule.id,)).fetchone()
    )
    spent = current is not None and (
        (current.kind == "once" and current.last_slot == due.at)
        or (
            current.kind != "once" and current.last_slot is not None and due.at <= current.last_slot
        )
    )
    if current is None or current != due.schedule or spent:
        return None
    db.execute("UPDATE schedules SET last_slot=? WHERE id=?", (due.at.isoformat(), due.schedule.id))
    conversation_id = uuid4().hex
    db.execute(
        "INSERT INTO conversations (id, title, created_at, approval_mode) VALUES (?, ?, ?, ?)",
        (conversation_id, None, stamp, mode),
    )
    return conversation_id


def _conversation_mode(db: sqlite3.Connection, conversation_id: str | None) -> ApprovalMode | None:
    """The chat's own approval mode; None when the chat vanished."""
    row = cast(
        tuple[ApprovalMode] | None,
        db.execute(
            "SELECT approval_mode FROM conversations WHERE id=?", (conversation_id,)
        ).fetchone(),
    )
    return row[0] if row is not None else None


def _insert_message_and_run(
    db: sqlite3.Connection,
    message: MessageRun,
    conversation_id: str,
    mode: ApprovalMode,
    schedule_id: str | None,
    stamp: str,
) -> Run:
    db.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at)"
        " VALUES (?, ?, 'user', ?, ?)",
        (uuid4().hex, conversation_id, message.text, stamp),
    )
    run = Run(
        uuid4().hex,
        conversation_id,
        "running",
        stamp,
        None,
        mode,
        message.provider,
        schedule_id,
    )
    db.execute(
        "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider,"
        " schedule_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            run.id,
            run.conversation_id,
            run.status,
            run.created_at,
            run.approval_mode,
            run.provider,
            run.schedule_id,
        ),
    )
    return run


def latest_finished_for_prompt(path: Path, title: str, prompt: str) -> datetime | None:
    """Find the last finish of the dedicated conversation used for memory maintenance."""
    with closing(connect(path)) as db:
        row = cast(
            tuple[str | None] | None,
            db.execute(
                "SELECT MAX(r.finished_at) FROM runs r"
                " JOIN conversations c ON c.id = r.conversation_id"
                " WHERE c.title = ? AND r.schedule_id IS NULL AND EXISTS ("
                " SELECT 1 FROM messages m WHERE m.conversation_id = c.id AND m.role = 'user'"
                " AND m.id = (SELECT u.id FROM messages u WHERE u.conversation_id = c.id"
                " AND u.role = 'user' ORDER BY u.rowid LIMIT 1) AND m.text = ?)",
                (title, prompt),
            ).fetchone(),
        )
    stamp = row[0] if row is not None else None
    return datetime.fromisoformat(stamp) if stamp is not None else None
