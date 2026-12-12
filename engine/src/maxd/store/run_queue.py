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

logger = logging.getLogger(__name__)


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
    folded, turkish = search_keys(message.text)
    db.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at,"
        " search_text, search_text_tr) VALUES (?, ?, 'user', ?, ?, ?, ?)",
        (uuid4().hex, conversation_id, message.text, stamp, folded, turkish),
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


def record_skipped_schedule(path: Path, due: DueSlot) -> bool:
    """Record a one-off skipped as too late, consuming its slot once.

    The claim, the chat, the prompt and a terminal error run commit
    together, like ``enqueue``: the Activity feed derives its row
    from that run, so the owner sees the skip and why. False when
    the schedule moved on after the snapshot, so the next tick
    offers the fresh one and the skip records then.
    """
    stamp = datetime.now(UTC).isoformat()
    schedule = due.schedule
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        conversation_id = _claim_schedule(db, due, stamp, schedule.approval_mode)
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
                json.dumps({"type": "error", "code": TOO_LATE_CODE, "message": TOO_LATE_MESSAGE}),
                stamp,
            ),
        )
    return True
