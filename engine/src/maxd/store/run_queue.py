"""Atomically record a user message and the ordinary run that answers it."""

import json
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.schedules.due import TOO_LATE_CODE, TOO_LATE_MESSAGE, DueSlot
from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect
from maxd.store.goals import schedule_from_row
from maxd.store.policy import BLOCKED_START_RULE, start_rule_in
from maxd.store.runs import Run
from maxd.store.schedule_home import resolve_home

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MessageRun:
    conversation_id: str | None
    text: str
    provider: str
    approval_mode: ApprovalMode
    due: DueSlot | None


def enqueue(path: Path, message: MessageRun) -> Run | None:
    """Store a run and its prompt in one commit; claim a schedule slot with it.

    A scheduled run appends to its schedule's home chat (task 566) as
    a ``queued`` run behind whatever that chat is doing, its prompt
    stored as a ``scheduled_event`` user turn linked to the run; the
    slot is consumed when the row is stored, so the slot starts at
    most once. An ordinary run (an engine job) starts ``running`` in
    its chat as before. Return None if the target chat vanished or
    another writer changed/claimed the schedule after the scheduler
    read it; then nothing is stored and the slot is not consumed.
    """
    stamp = datetime.now(UTC).isoformat()
    due = message.due
    schedule_id = due.schedule.id if due else None
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if due is not None:
            conversation_id = _claim_schedule(db, due, stamp)
            mode = message.approval_mode
        else:
            conversation_id = message.conversation_id
            mode = _conversation_mode(db, conversation_id)
        if conversation_id is None or mode is None:
            return None
        # Bind the start rule with the mode, in this transaction (task
        # 386). An unreadable policy binds Block for every category,
        # and says so in the log.
        rule = start_rule_in(db, mode)
        if rule is None:
            logger.warning(
                "start_rule_policy_unreadable",
                extra={"conversation_id": conversation_id},
            )
            rule = BLOCKED_START_RULE
        run = _insert_message_and_run(db, message, conversation_id, mode, schedule_id, stamp)
        run = replace(run, start_rule=rule)
    return run


def _claim_schedule(db: sqlite3.Connection, due: DueSlot, stamp: str) -> str | None:
    """Claim the due slot and resolve its home chat; None when it moved on."""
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
    return resolve_home(db, current, stamp)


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
    run = Run(
        uuid4().hex,
        conversation_id,
        "queued" if schedule_id is not None else "running",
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
    folded, turkish = search_keys(message.text)
    # A scheduled turn links to its run and carries its kind, so the
    # chat queue can claim it and history can tell it from an owner
    # turn. An engine job's prompt stays unlinked, as before.
    db.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id, kind,"
        " search_text, search_text_tr) VALUES (?, ?, 'user', ?, ?, ?, ?, ?, ?)",
        (
            uuid4().hex,
            conversation_id,
            message.text,
            stamp,
            run.id if schedule_id is not None else None,
            "scheduled_event" if schedule_id is not None else None,
            folded,
            turkish,
        ),
    )
    return run


def latest_tidy_finish(path: Path) -> datetime | None:
    """Find the last finish of a memory tidy run, for the cooldown across restart.

    Tidy conversations carry the stable ``title_kind = 'memory_tidy'``
    marker, so the match does not depend on the title or prompt wording:
    rewording them cannot skip the gap, and an owner chat with the same
    words cannot impose one.
    """
    with closing(connect(path)) as db:
        row = cast(
            tuple[str | None] | None,
            db.execute(
                "SELECT MAX(r.finished_at) FROM runs r"
                " JOIN conversations c ON c.id = r.conversation_id"
                " WHERE c.title_kind = 'memory_tidy' AND r.schedule_id IS NULL"
                " AND r.finished_at IS NOT NULL"
            ).fetchone(),
        )
    stamp = row[0] if row is not None else None
    return datetime.fromisoformat(stamp) if stamp is not None else None


def record_skipped_schedule(
    path: Path, due: DueSlot, code: str = TOO_LATE_CODE, message: str = TOO_LATE_MESSAGE
) -> bool:
    """Record a slot skipped without running, consuming it once.

    A one-off too late to run and a waiting slot stop everything
    skipped both land here; ``code`` and ``message`` say which. The
    claim, the home chat, the prompt and a terminal error run commit
    together, like ``enqueue``: the Activity feed derives its row
    from that run, so the owner sees the skip and why. False when
    the schedule moved on after the snapshot, so the next tick
    offers the fresh one and the skip records then. The run never
    ran, so on purpose it writes no diagnostics ``run_finalized``
    line.
    """
    stamp = datetime.now(UTC).isoformat()
    schedule = due.schedule
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        conversation_id = _claim_schedule(db, due, stamp)
        if conversation_id is None:
            return False
        run = _insert_message_and_run(
            db,
            MessageRun(None, schedule.prompt, schedule.provider, schedule.approval_mode, due),
            conversation_id,
            schedule.approval_mode,
            schedule.id,
            stamp,
        )
        db.execute(
            "UPDATE runs SET status = 'error', finished_at = ? WHERE id = ?",
            (stamp, run.id),
        )
        db.execute(
            "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, 'error', ?, ?)",
            (
                run.id,
                json.dumps({"type": "error", "code": code, "message": message}),
                stamp,
            ),
        )
    return True
