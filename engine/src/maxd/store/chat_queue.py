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
from maxd.providers.base import Done, Error, event_to_dict
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect
from maxd.store.run_wake import notify_run_changed
from maxd.store.runs import Run, RunRow, run_from_row
from maxd.store.skills import SkillError, active_revision, invocation_pin, pin_invocation

logger = logging.getLogger(__name__)

_RUN_FIELDS = (
    "id, conversation_id, status, created_at, finished_at, approval_mode, provider, schedule_id"
)
_QUEUE_OWNER = "EXISTS (SELECT 1 FROM messages WHERE run_id = runs.id AND role = 'user')"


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
    *,
    skill: SkillInvocation | None = None,
) -> str | None:
    result = admit_chat_message(path, conversation_id, text, provider, message_id, skill=skill)
    return result.run_id if result is not None else None


def _require_skill_chat(db: sqlite3.Connection, conversation_id: str) -> None:
    owner_chat = db.execute(
        "SELECT id FROM conversations AS c WHERE id = ? AND title_kind = 'literal'"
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
    *,
    skill: SkillInvocation | None = None,
) -> ChatAdmission | None:
    run_id = uuid4().hex
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if message_id is not None:
            row = cast(
                "tuple[str, str, str, str | None] | None",
                db.execute(
                    "SELECT conversation_id, text, role, run_id FROM messages WHERE id = ?",
                    (message_id,),
                ).fetchone(),
            )
            if row is not None:
                return ChatAdmission(
                    _same_queue_request(db, row, conversation_id, text, skill), False
                )
        if skill is not None:
            _require_skill_chat(db, conversation_id)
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
        folded, turkish = search_keys(text)
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
            " search_text, search_text_tr) VALUES (?, ?, 'user', ?, ?, ?, ?, ?)",
            (message_id or uuid4().hex, conversation_id, text, stamp, run_id, folded, turkish),
        )
    return ChatAdmission(run_id, True)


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


def claim_next_chat_message(path: Path, conversation_id: str) -> Run | None:
    """Only the oldest waiting record may claim an idle chat."""
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = cast(
            "RunRow | None",
            db.execute(
                "UPDATE runs SET status = 'running', chat_started = 1, approval_mode ="
                " (SELECT approval_mode FROM conversations WHERE id = runs.conversation_id)"
                " WHERE rowid = (SELECT rowid FROM runs WHERE conversation_id = ?"
                f" AND status = 'queued' AND {_QUEUE_OWNER} ORDER BY rowid LIMIT 1)"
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
        if reply:
            folded, turkish = search_keys(reply)
            db.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
                " search_text, search_text_tr, items_json, items_schema)"
                " VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?)",
                (
                    uuid4().hex,
                    run.conversation_id,
                    reply,
                    now,
                    run.id,
                    folded,
                    turkish,
                    items_json,
                    items_schema,
                ),
            )
        db.execute(
            "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
            (run.id, data["type"], json.dumps(data), now),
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
