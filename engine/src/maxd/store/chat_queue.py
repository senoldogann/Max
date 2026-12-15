"""Durable acceptance, serial claims, and atomic completion of chat messages."""

import hashlib
import json
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.diagnostics.current import write_run_end
from maxd.providers.base import Done, Error
from maxd.providers.events import event_to_dict
from maxd.reply_to import ReplyTarget, check_target, prompt_quote, resolve_reply
from maxd.rich_items import decode_items
from maxd.run_summary import write_run_summary
from maxd.store.attachments import claim_rows, unclaimed_rows
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect
from maxd.store.run_reply import ReplyItems, insert_reply, insert_terminal_event
from maxd.store.run_wake import notify_run_changed
from maxd.store.runs import Run, RunRow, run_from_row
from maxd.store.skills import SkillError, active_revision, invocation_pin, pin_invocation

logger = logging.getLogger(__name__)

_RUN_FIELDS = (
    "id, conversation_id, status, created_at, finished_at, approval_mode, provider, "
    "schedule_id, steered_into"
)
#: A queued run the chat queue owns: an owner message waiting its turn, or
#: a resume run (task 333), which stores no owner message of its own.
_QUEUE_OWNER = (
    "(EXISTS (SELECT 1 FROM messages WHERE run_id = runs.id AND role = 'user')"
    " OR EXISTS (SELECT 1 FROM run_resumes WHERE new_run_id = runs.id))"
)


class MessageIDConflict(Exception):
    """An existing message ID was reused for different content or a different chat."""


@dataclass(frozen=True, slots=True)
class SkillInvocation:
    skill_id: str
    revision: int

    def digest(self, owner_text: str) -> str:
        data = json.dumps([self.skill_id, self.revision, owner_text], ensure_ascii=True)
        return hashlib.sha256(data.encode("ascii")).hexdigest()


def _same_queue_request(
    db: sqlite3.Connection,
    row: tuple[str, str, str, str | None],
    conversation_id: str,
    text: str,
    skill: SkillInvocation | None,
) -> str:
    if row[0] != conversation_id or row[2] != "user" or row[3] is None:
        raise MessageIDConflict
    run_id = row[3]
    pin = invocation_pin(db, run_id)
    if skill is None:
        matches = pin is None and row[1] == text
    else:
        matches = pin is not None and pin.request_digest == skill.digest(text)
    if not matches:
        raise MessageIDConflict
    return run_id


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


def _claimed_attachment_ids(db: sqlite3.Connection, message_id: str) -> set[str]:
    return {
        item[0]
        for item in cast(
            "list[tuple[str]]",
            db.execute("SELECT id FROM attachments WHERE message_id = ?", (message_id,)).fetchall(),
        )
    }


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
) -> ChatAdmission | None:
    run_id = uuid4().hex
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if message_id is not None:
            row = cast(
                "tuple[str, str, str, str | None, *tuple[str | None, ...]] | None",
                db.execute(
                    "SELECT conversation_id, text, role, run_id, reply_to_message_id,"
                    " reply_to_item_id, reply_to_option_id, reply_to_card_url"
                    " FROM messages WHERE id = ?",
                    (message_id,),
                ).fetchone(),
            )
            if row is not None:
                existing = _same_queue_request(db, row[:4], conversation_id, text, skill)
                if _claimed_attachment_ids(db, message_id) != set(attachment_ids):
                    raise MessageIDConflict
                stored_reply = (
                    ReplyTarget(row[4], row[5], row[6], row[7]) if row[4] is not None else None
                )
                if stored_reply != reply_to:
                    raise MessageIDConflict
                return ChatAdmission(existing, False)
        if skill is not None:
            _require_skill_chat(db, conversation_id)
        if reply_to is not None:
            target_row = db.execute(
                "SELECT conversation_id, items_json, items_schema FROM messages WHERE id = ?",
                (reply_to.message_id,),
            ).fetchone()
            check_target(
                reply_to,
                conversation_id=conversation_id,
                target_conversation_id=target_row[0] if target_row else None,
                items=decode_items(target_row[1], target_row[2]) if target_row else None,
            )
        if attachment_ids:
            unclaimed_rows(db, conversation_id, attachment_ids)
        stamp = datetime.now(UTC).isoformat()
        inserted = db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider)"
            " SELECT ?, id, 'queued', ?, approval_mode, ? FROM conversations WHERE id = ?",
            (run_id, stamp, provider, conversation_id),
        )
        if inserted.rowcount != 1:
            return None
        if skill is not None:
            selected = active_revision(db, skill.skill_id, skill.revision)
            pin_invocation(db, run_id, skill.skill_id, skill.revision, skill.digest(text))
            text = f"/{selected.slug} {text}" if text else f"/{selected.slug}"
        stored_message_id = message_id or uuid4().hex
        folded, turkish = search_keys(text)
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
            " search_text, search_text_tr, reply_to_message_id, reply_to_item_id,"
            " reply_to_option_id, reply_to_card_url)"
            " VALUES (?, ?, 'user', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                stored_message_id,
                conversation_id,
                text,
                stamp,
                run_id,
                folded,
                turkish,
                reply_to.message_id if reply_to else None,
                reply_to.item_id if reply_to else None,
                reply_to.option_id if reply_to else None,
                reply_to.card_url if reply_to else None,
            ),
        )
        claim_rows(db, stored_message_id, attachment_ids)
    return ChatAdmission(run_id, True)


def accept_new_chat(path: Path, title: str, text: str, provider: str) -> tuple[str, str]:
    """Open a chat and queue its first message in one commit.

    The conversation (Ask Risky, titled with owner text), the user message
    and the queued run land together or not at all, so a failed accept
    leaves no empty chat and a committed one is dispatched even if the
    claim that follows fails. Returns (conversation_id, run_id).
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
            "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider)"
            " VALUES (?, ?, 'queued', ?, 'ask_risky', ?)",
            (run_id, conversation_id, stamp, provider),
        )
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
            " search_text, search_text_tr) VALUES (?, ?, 'user', ?, ?, ?, ?, ?)",
            (uuid4().hex, conversation_id, text, stamp, run_id, folded, turkish),
        )
    return conversation_id, run_id


def existing_message_run(
    path: Path, conversation_id: str, text: str, message_id: str | None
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
    if row is None or row[:3] != (conversation_id, text, "user"):
        return None
    return row[3]


def current_chat_text(path: Path, run: Run) -> str | None:
    """Read only the authenticated user message accepted for this run, not its transcript.

    A reply carries its fenced quote before the owner's words (task
    275): Go sees no history, so the quote is its only referent.
    """
    with closing(connect(path)) as db:
        row = cast(
            "tuple[str, str | None, str | None, str | None, str | None] | None",
            db.execute(
                "SELECT text, reply_to_message_id, reply_to_item_id, reply_to_option_id,"
                " reply_to_card_url FROM messages WHERE run_id = ? AND conversation_id = ?"
                " AND role = 'user'",
                (run.id, run.conversation_id),
            ).fetchone(),
        )
        if row is None:
            return None
        if row[1] is None:
            return row[0]
        target = ReplyTarget(row[1], row[2], row[3], row[4])
        original = db.execute(
            "SELECT role, text, items_json, items_schema FROM messages WHERE id = ?",
            (target.message_id,),
        ).fetchone()
    resolved = resolve_reply(
        target,
        author=original[0] if original else None,
        text=original[1] if original else None,
        items=decode_items(original[2], original[3]) if original else None,
    )
    quote = prompt_quote(target, resolved, original[1] if original else None)
    return f"{quote}\n\n{row[0]}" if row[0] else quote


def message_id_taken(path: Path, message_id: str | None) -> bool:
    """Whether a message with this client id is already stored, in any chat."""
    if message_id is None:
        return False
    with closing(connect(path)) as db:
        row = db.execute("SELECT 1 FROM messages WHERE id = ?", (message_id,)).fetchone()
    return row is not None


def claim_next_chat_message(
    path: Path, conversation_id: str, *, include_scheduled: bool = True
) -> Run | None:
    """Only the oldest waiting record may claim an idle chat.

    An owner message takes the chat's current approval mode; a
    scheduled run queued in its home chat keeps the schedule's own
    mode, whatever the chat's mode is (task 566).

    ``include_scheduled`` is false while the scheduler-wide hold is on:
    a scheduled row then stays queued for the next advance after the
    hold lifts, instead of starting under it (task 448). Owner messages
    are claimed either way: the hold pauses schedules, not chats.
    """
    scheduled_filter = "" if include_scheduled else " AND schedule_id IS NULL"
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
                " ORDER BY rowid LIMIT 1)"
                " AND NOT EXISTS (SELECT 1 FROM runs AS running"
                " WHERE running.conversation_id = runs.conversation_id"
                " AND running.status = 'running')"
                f" RETURNING {_RUN_FIELDS}",
                (conversation_id,),
            ).fetchone(),
        )
    run = run_from_row(row) if row is not None else None
    if run is not None:
        # chat_started flipped: a watching SSE reader can send "started".
        notify_run_changed(path, run.id)
    return run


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
        write_run_summary(db, run.id, reply, event.message if isinstance(event, Error) else None)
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
