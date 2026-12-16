"""Atomically record a user message and the ordinary run that answers it."""

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.schedules.due import TOO_LATE_CODE, TOO_LATE_MESSAGE, DueSlot
from maxd.schedules.models import ApprovalMode, ScheduleOut
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect
from maxd.store.runs import Run, RunKind
from maxd.store.schedule_home import resolve_home
from maxd.store.schedule_insert import schedule_from_row
from maxd.store.start_policy import bind_start_policy


@dataclass(frozen=True, slots=True)
class MessageRun:
    conversation_id: str | None
    text: str
    provider: str
    approval_mode: ApprovalMode
    due: DueSlot | None
    #: Set instead of ``due`` for a signed hook call: the schedule it
    #: starts now, without claiming any slot of it.
    hook_schedule: ScheduleOut | None = None
    #: Set instead of ``due`` for an owner Run now: the schedule it
    #: runs once in its home chat, without claiming any slot of it.
    run_now: ScheduleOut | None = None
    #: Persisted as ``runs.kind``; private passes name themselves,
    #: scheduled entry points pass ``scheduled``.
    kind: RunKind = "chat"
    #: Feed Generate (task 659): fresh engine conversation, run marked
    #: ``feed``, no schedule behind it.
    feed: bool = False


def enqueue(path: Path, message: MessageRun) -> Run | None:
    """Store a run and its prompt in one commit; claim a schedule slot with it.

    A scheduled run appends to its schedule's home chat (task 566) as
    a ``queued`` run behind whatever that chat is doing, its prompt
    stored as a ``scheduled_event`` user turn linked to the run; the
    slot is consumed when the row is stored, so the slot starts at
    most once. A hook run starts ``running`` in a fresh chat of its
    own, never the home chat: its payload is untrusted, and one call
    must not taint the chat every later slot appends to. A feed
    generate starts ``running`` in a fresh engine chat of its own. An
    ordinary run (an engine job) starts ``running`` in its chat as before.
    Return None if the target chat vanished or
    another writer changed/claimed the schedule after the scheduler
    read it; then nothing is stored and the slot is not consumed.
    """
    stamp = datetime.now(UTC).isoformat()
    due = message.due
    hook = message.hook_schedule
    manual = message.run_now
    schedule_id = due.schedule.id if due else hook.id if hook else manual.id if manual else None
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if due is not None:
            conversation_id = _claim_schedule(db, due, stamp)
            mode = message.approval_mode
        elif hook is not None:
            conversation_id = _open_hook_conversation(db, hook, message.approval_mode, stamp)
            mode = message.approval_mode
        elif manual is not None:
            conversation_id = _open_run_now_conversation(db, manual, stamp)
            mode = message.approval_mode
        elif message.feed:
            conversation_id = _insert_conversation(db, stamp, message.approval_mode, engine=True)
            mode = message.approval_mode
        else:
            conversation_id = message.conversation_id
            mode = _conversation_mode(db, conversation_id)
        if conversation_id is None or mode is None:
            return None
        run = _insert_message_and_run(db, message, conversation_id, mode, schedule_id, stamp)
        return bind_start_policy(db, run)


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


def _insert_conversation(
    db: sqlite3.Connection, stamp: str, mode: ApprovalMode, *, engine: bool = False
) -> str:
    conversation_id = uuid4().hex
    # A feed chat is an engine chat: out of the chat list, one per
    # generate, still readable by id to discuss the post.
    db.execute(
        "INSERT INTO conversations (id, title, created_at, approval_mode, kind)"
        " VALUES (?, ?, ?, ?, ?)",
        (conversation_id, None, stamp, mode, "engine" if engine else "chat"),
    )
    return conversation_id


def _open_hook_conversation(
    db: sqlite3.Connection, schedule: ScheduleOut, mode: ApprovalMode, stamp: str
) -> str | None:
    """Open a hook run's chat at ``mode``; None when the schedule moved on.

    ``mode`` is the run's, not the schedule's: a hook run is Ask Risky
    whatever its schedule's mode (``HOOK_APPROVAL_MODE``). The chat is
    tainted in the same transaction, before its run can start.

    No slot is claimed: ``last_slot`` stays exactly as it was, so the
    schedule's own next slot still fires. The fields that shape the
    run (prompt, provider, approval mode, desktop need, zone) must
    still match the snapshot the launcher read, and the schedule must
    still be on; a hook call that waited in the queue while the owner
    paused or tightened the schedule does not start. Bookkeeping a
    concurrent slot changes (``last_slot``, the failure streak) does
    not refuse it.
    """
    db.row_factory = sqlite3.Row
    current = schedule_from_row(
        db.execute("SELECT * FROM schedules WHERE id=?", (schedule.id,)).fetchone()
    )
    if current is None or not current.enabled:
        return None
    shaped = (current.prompt, current.provider, current.approval_mode)
    shaped += (current.needs_desktop, current.timezone)
    snapshot = (schedule.prompt, schedule.provider, schedule.approval_mode)
    snapshot += (schedule.needs_desktop, schedule.timezone)
    if shaped != snapshot:
        return None
    conversation_id = _insert_conversation(db, stamp, mode)
    mark_hook_conversation_tainted(db, conversation_id, schedule.id)
    return conversation_id


def _open_run_now_conversation(
    db: sqlite3.Connection, schedule: ScheduleOut, stamp: str
) -> str | None:
    """The home chat for a Run now; None when the schedule moved on.

    Like a hook call it claims no slot: ``last_slot`` stays as it was,
    so the schedule's own next slot still fires. The fields that shape
    the run must still match the snapshot the launcher read, and the
    schedule must still be on.
    """
    db.row_factory = sqlite3.Row
    current = schedule_from_row(
        db.execute("SELECT * FROM schedules WHERE id=?", (schedule.id,)).fetchone()
    )
    if current is None or not current.enabled:
        return None
    shaped = (current.prompt, current.provider, current.approval_mode)
    shaped += (current.needs_desktop, current.timezone)
    snapshot = (schedule.prompt, schedule.provider, schedule.approval_mode)
    snapshot += (schedule.needs_desktop, schedule.timezone)
    if shaped != snapshot:
        return None
    return resolve_home(db, current, stamp)


def mark_hook_conversation_tainted(
    db: sqlite3.Connection, conversation_id: str, schedule_id: str
) -> None:
    """Mark a hook run's conversation tainted (task 319).

    The payload is outside text, so the chat holds untrusted content
    from its first turn. The flag is set in the caller's transaction,
    the one that creates the conversation and its run, so no run can
    start from an untainted flag by racing it. It never clears.
    """
    _ = schedule_id
    db.execute("UPDATE conversations SET tainted = 1 WHERE id = ?", (conversation_id,))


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
        # A due slot and a Run now queue in their home chat; a hook run
        # spawns at once in its own fresh chat, so it starts running.
        "queued" if message.due is not None or message.run_now is not None else "running",
        stamp,
        None,
        mode,
        message.provider,
        schedule_id,
        kind=message.kind,
    )
    db.execute(
        "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider,"
        " schedule_id, kind, feed, chat_started) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run.id,
            run.conversation_id,
            run.status,
            run.created_at,
            run.approval_mode,
            run.provider,
            run.schedule_id,
            run.kind,
            int(message.feed),
            # A run stored ``running`` (hook, feed, engine job) has truly
            # started: mark it, or a later follow-up's history drops its
            # turns as a waiting message's (task 723). A queued slot or
            # Run now is marked by its chat-queue claim instead.
            int(run.status == "running"),
        ),
    )
    folded, turkish = search_keys(message.text)
    # A scheduled turn links to its run and carries its kind; a feed turn
    # links too (the feed titles the post from it) but is the owner's own
    # words, so no kind. An engine job's prompt stays unlinked.
    db.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id, kind,"
        " search_text, search_text_tr) VALUES (?, ?, 'user', ?, ?, ?, ?, ?, ?)",
        (
            uuid4().hex,
            conversation_id,
            message.text,
            stamp,
            run.id if schedule_id is not None or message.feed else None,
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
            MessageRun(
                None,
                schedule.prompt,
                schedule.provider,
                schedule.approval_mode,
                due,
                kind="scheduled",
            ),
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
