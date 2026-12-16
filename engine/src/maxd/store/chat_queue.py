"""Durable acceptance, serial claims, and atomic completion of chat messages."""

import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.agent.instant.admission import MessageSource
from maxd.diagnostics.current import write_run_end
from maxd.providers.base import Done, Error
from maxd.providers.events import event_to_dict
from maxd.reply_to import ReplyTarget
from maxd.run_summary import write_run_summary
from maxd.store.attachments import claim_rows, unclaimed_rows
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect
from maxd.store.owner_send import MessageIDConflict as MessageIDConflict
from maxd.store.owner_send import OwnerSend, insert_owner_message, replayed_run
from maxd.store.owner_send import SkillInvocation as SkillInvocation
from maxd.store.reply_targets import check_reply_target, stored_reply_target
from maxd.store.run_reply import ReplyItems, insert_reply, insert_terminal_event
from maxd.store.run_wake import notify_run_changed
from maxd.store.runs import Run, RunRow, run_from_row
from maxd.store.scheduled_retry_claims import STALE_RETRY_ERROR, end_stale_retry_at_claim
from maxd.store.skills import SkillError, active_revision, pin_invocation
from maxd.store.start_policy import bind_start_policy
from maxd.turn_location import TurnLocation

logger = logging.getLogger(__name__)

_RUN_FIELDS = (
    "id, conversation_id, status, created_at, finished_at, approval_mode, provider, "
    "schedule_id, steered_into, kind"
)
#: A queued run the chat queue owns: an owner message waiting its turn, or
#: a resume run (task 333), which stores no owner message of its own.
_QUEUE_OWNER = (
    "(EXISTS (SELECT 1 FROM messages WHERE run_id = runs.id AND role = 'user')"
    " OR EXISTS (SELECT 1 FROM run_resumes WHERE new_run_id = runs.id))"
)


@dataclass(frozen=True, slots=True)
class ChatAdmission:
    run_id: str
    created: bool


def accept_chat_message(
    path: Path,
    conversation_id: str,
    text: str,
    provider: str,
    message_id: str | None,
    attachment_ids: tuple[str, ...] = (),
    *,
    skill: SkillInvocation | None = None,
    reply_to: ReplyTarget | None = None,
    source: MessageSource | None = None,
) -> str | None:
    result = admit_chat_message(
        path,
        conversation_id,
        text,
        provider,
        message_id,
        attachment_ids,
        skill=skill,
        reply_to=reply_to,
        source=source,
    )
    return result.run_id if result is not None else None


def _require_skill_chat(db: sqlite3.Connection, conversation_id: str) -> None:
    owner_chat = db.execute(
        "SELECT id FROM conversations AS c WHERE id = ? AND kind = 'chat'"
        " AND title_kind = 'literal'"
        " AND NOT EXISTS (SELECT 1 FROM runs AS r WHERE r.conversation_id = c.id"
        " AND r.schedule_id IS NOT NULL)",
        (conversation_id,),
    ).fetchone()
    if owner_chat is None:
        raise SkillError("skill_unavailable")


def admit_chat_message(
    path: Path,
    conversation_id: str,
    text: str,
    provider: str,
    message_id: str | None,
    attachment_ids: tuple[str, ...] = (),
    *,
    skill: SkillInvocation | None = None,
    reply_to: ReplyTarget | None = None,
    location: TurnLocation | None = None,
    source: MessageSource | None = None,
) -> ChatAdmission | None:
    """Store an owner message and its queued run in one transaction.

    A retry with a stored message id replays its run when the text, files and
    reply target and location all match, and is a conflict otherwise. A new message's reply
    target is checked here, against the rows it commits with (task 641).
    """
    send = OwnerSend(
        conversation_id, text, message_id, attachment_ids, skill, reply_to, location, source
    )
    run_id = uuid4().hex
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        existing = replayed_run(db, send)
        if existing is not None:
            return ChatAdmission(existing, False)
        if skill is not None:
            _require_skill_chat(db, conversation_id)
        if attachment_ids:
            unclaimed_rows(db, conversation_id, attachment_ids)
        stamp = datetime.now(UTC).isoformat()
        inserted = db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider,"
            " kind) SELECT ?, id, 'queued', ?, approval_mode, ?, 'chat'"
            " FROM conversations WHERE id = ?",
            (run_id, stamp, provider, conversation_id),
        )
        if inserted.rowcount != 1:
            return None
        # After the chat is known to exist, so a missing chat stays a 404;
        # a refusal here rolls the run row back with the transaction.
        if reply_to is not None:
            check_reply_target(db, conversation_id, reply_to)
        if skill is not None:
            selected = active_revision(db, skill.skill_id, skill.revision)
            pin_invocation(db, run_id, skill.skill_id, skill.revision, skill.digest(text))
            text = f"/{selected.slug} {text}" if text else f"/{selected.slug}"
        stored_message_id = insert_owner_message(db, send, text, stamp, run_id)
        claim_rows(db, stored_message_id, attachment_ids)
    return ChatAdmission(run_id, True)


def accept_new_chat(path: Path, title: str, text: str, provider: str) -> tuple[str, str]:
    """Open a chat and queue its first message in one commit.

    The conversation (Ask Risky, titled with owner text), the user message
    and the queued run land together or not at all, so a failed accept
    leaves no empty chat and a committed one is dispatched even if the
    claim that follows fails. Only an accepted idea opens a chat this
    way, so its prompt is stored with origin ``idea``: Max wrote it, and
    a reply's quote must not call it the owner's (task 641). Returns
    (conversation_id, run_id).
    """
    conversation_id, run_id = uuid4().hex, uuid4().hex
    stamp = datetime.now(UTC).isoformat()
    title_folded, title_turkish = search_keys(title)
    folded, turkish = search_keys(text)
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "INSERT INTO conversations (id, title, created_at, approval_mode, title_kind,"
            " title_search, title_search_tr) VALUES (?, ?, ?, 'ask_risky', 'literal', ?, ?)",
            (conversation_id, title, stamp, title_folded, title_turkish),
        )
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider,"
            " kind) VALUES (?, ?, 'queued', ?, 'ask_risky', ?, 'chat')",
            (run_id, conversation_id, stamp, provider),
        )
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
            " search_text, search_text_tr, origin) VALUES (?, ?, 'user', ?, ?, ?, ?, ?, 'idea')",
            (uuid4().hex, conversation_id, text, stamp, run_id, folded, turkish),
        )
    return conversation_id, run_id


def existing_message_run(
    path: Path,
    conversation_id: str,
    text: str,
    message_id: str | None,
    reply_to: ReplyTarget | None = None,
) -> str | None:
    """The run an earlier send of this message already made, if there was one.

    ``accept_chat_message`` dedupes on the message id; this reads the record
    first, so the admission line can say a send was replayed, not created.
    """
    if message_id is None:
        return None
    with closing(connect(path)) as db:
        row = cast(
            "tuple[str, str, str, str | None] | None",
            db.execute(
                "SELECT conversation_id, text, role, run_id FROM messages WHERE id = ?",
                (message_id,),
            ).fetchone(),
        )
        target = stored_reply_target(db, message_id)
    if row is None or row[:3] != (conversation_id, text, "user") or target != reply_to:
        return None
    return row[3]


def current_chat_text(path: Path, run: Run) -> str | None:
    """Read only the authenticated user message accepted for this run, not its transcript."""
    with closing(connect(path)) as db:
        row = cast(
            "tuple[str] | None",
            db.execute(
                "SELECT text FROM messages WHERE run_id = ? AND conversation_id = ? AND role"
                " = 'user'",
                (run.id, run.conversation_id),
            ).fetchone(),
        )
    return row[0] if row is not None else None


@dataclass(frozen=True, slots=True)
class CurrentChatMessage:
    """The run's own owner message, as instant admission judges it (task 691)."""

    source: MessageSource | None
    origin: str | None
    reply_to: bool
    attachments: bool
    #: A queued message already steered into this run (task 340).
    steered: bool


def current_chat_message(path: Path, run: Run) -> CurrentChatMessage | None:
    """The admission facts of the message accepted for this run, never a newer one."""
    with closing(connect(path)) as db:
        row = cast(
            "tuple[MessageSource | None, str | None, int, int, int] | None",
            db.execute(
                "SELECT m.source, m.origin, m.reply_to_message_id IS NOT NULL,"
                " EXISTS (SELECT 1 FROM attachments a WHERE a.message_id = m.id),"
                " EXISTS (SELECT 1 FROM runs r WHERE r.steered_into = ?)"
                " FROM messages m WHERE m.run_id = ? AND m.conversation_id = ?"
                " AND m.role = 'user'",
                (run.id, run.id, run.conversation_id),
            ).fetchone(),
        )
    if row is None:
        return None
    return CurrentChatMessage(row[0], row[1], bool(row[2]), bool(row[3]), bool(row[4]))


def message_id_taken(path: Path, message_id: str | None) -> bool:
    """Whether a message with this client id is already stored, in any chat."""
    if message_id is None:
        return False
    with closing(connect(path)) as db:
        row = db.execute("SELECT 1 FROM messages WHERE id = ?", (message_id,)).fetchone()
    return row is not None


def claim_next_chat_message(
    path: Path,
    conversation_id: str,
    *,
    include_scheduled: bool = True,
    reserved_schedules: tuple[str, ...] = (),
) -> Run | None:
    """Claim the oldest eligible record, or return an ended stale retry.

    An owner message takes the chat's current approval mode; a
    scheduled run queued in its home chat keeps the schedule's own
    mode, whatever the chat's mode is (task 566).

    An unheld pre-read can go stale before this transaction: check the
    durable hold again in the claim (task 841). Keep excluding scheduled
    rows when the pre-read said held or failed (task 448). Owner messages
    are claimed either way: the hold pauses schedules, not chats.
    """
    scheduled_filter = (
        " AND (schedule_id IS NULL OR NOT EXISTS (SELECT 1 FROM scheduler_state"
        " WHERE id = 1 AND paused = 1))"
        if include_scheduled
        else " AND schedule_id IS NULL"
    )
    # Only manual scheduled resumes need a prior queue reservation (task 771).
    reserved = ", ".join("?" for _ in reserved_schedules) or "NULL"
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = cast(
            "RunRow | None",
            db.execute(
                # A scheduled resume keeps the approval mode its schedule
                # ran with; a chat run takes the chat's current mode.
                "UPDATE runs SET status = 'running', chat_started = 1, approval_mode ="
                " CASE WHEN schedule_id IS NOT NULL THEN approval_mode"
                " ELSE (SELECT approval_mode FROM conversations"
                " WHERE id = runs.conversation_id) END"
                " WHERE rowid = (SELECT rowid FROM runs WHERE conversation_id = ?"
                f" AND status = 'queued' AND {_QUEUE_OWNER}{scheduled_filter}"
                f" AND (schedule_id IS NULL OR id IN ({reserved}) OR NOT EXISTS"
                " (SELECT 1 FROM run_resumes WHERE new_run_id = runs.id AND kind = 'manual'))"
                " ORDER BY rowid LIMIT 1)"
                " AND NOT EXISTS (SELECT 1 FROM runs AS running"
                " WHERE running.conversation_id = runs.conversation_id"
                " AND running.status = 'running')"
                f" RETURNING {_RUN_FIELDS}",
                (conversation_id, *reserved_schedules),
            ).fetchone(),
        )
        if row is None:
            return None
        run = run_from_row(row)
        ended = end_stale_retry_at_claim(db, run.id) if run.schedule_id is not None else None
        if ended is not None:
            run = replace(run, status="error", finished_at=ended)
        run = bind_start_policy(db, run)
    if run.status == "error" and run.finished_at is not None:
        write_run_end(run.id, STALE_RETRY_ERROR, run.created_at, run.finished_at)
    notify_run_changed(path, run.id)
    return run


def return_unstarted(path: Path, run_id: str) -> None:
    """Give back this worker's unspawned claim, never a run a stop ended."""
    with closing(connect(path)) as db, db:
        db.execute(
            "UPDATE runs SET status = 'queued', chat_started = 0"
            " WHERE id = ? AND status = 'running' AND chat_started = 1",
            (run_id,),
        )
    notify_run_changed(path, run_id)


def waiting_chats(path: Path) -> list[str]:
    with closing(connect(path)) as db:
        return [
            row[0]
            for row in cast(
                "list[tuple[str]]",
                db.execute(
                    "SELECT DISTINCT conversation_id FROM runs"
                    f" WHERE status = 'queued' AND {_QUEUE_OWNER}"
                ).fetchall(),
            )
        ]


def finish_chat_message(
    path: Path,
    run: Run,
    event: Error | Done,
    reply: str,
    items_json: str | None = None,
    items_schema: int | None = None,
    tool_digest: str | None = None,
) -> bool:
    """Commit the transcript, terminal event and status as one outcome."""
    data = event_to_dict(event)
    now = datetime.now(UTC).isoformat()
    with closing(connect(path)) as db, db:
        changed = db.execute(
            "UPDATE runs SET status = ?, finished_at = ? WHERE id = ? AND status = 'running'",
            ("done" if isinstance(event, Done) else "error", now, run.id),
        )
        if changed.rowcount != 1:
            logger.info("chat_completion_already_terminal", extra={"run_id": run.id})
            return False
        insert_reply(
            db,
            run.id,
            run.conversation_id,
            reply,
            now,
            ReplyItems(items_json, items_schema, tool_digest),
        )
        insert_terminal_event(db, run.id, data, now)
        if run.conversation_id is not None:
            write_run_summary(
                db, run.id, reply, event.message if isinstance(event, Error) else None
            )
    # The chat's own end: the one line this run gets, as on every other path,
    # and before the notify, as in try_end_run.
    write_run_end(run.id, event, run.created_at, now)
    notify_run_changed(path, run.id)
    return True


def waiting_run_ids(path: Path) -> set[str]:
    with closing(connect(path)) as db:
        return {
            row[0]
            for row in cast(
                "list[tuple[str]]",
                db.execute(
                    f"SELECT id FROM runs WHERE status = 'queued' AND {_QUEUE_OWNER}"
                ).fetchall(),
            )
        }
