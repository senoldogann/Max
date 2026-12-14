"""Cutting a chat back to one turn and recording the run that answers it.

Editing an owner message or asking for another answer rewrites the chat
from that turn: every later message is deleted, the cut runs stay in
``runs`` with their events (Activity keeps the record of what Max did),
and one fresh queued run answers the kept turn. Providers receive the
stored history on every run and keep no session between them, so the cut
is the whole of the provider-side reset; nothing else has to be reset.

The cut and the new run share one ``BEGIN IMMEDIATE`` transaction, so a
send accepted meanwhile either refuses this revision or lands after it.

Turns are cut in transcript order, not insert order (task 566): a
scheduled turn queued behind a running owner question is inserted
before that question's reply but placed after it, so a reply resolves
its owner message through their shared ``run_id`` and the cut takes
every later turn with it. A scheduled turn and its reply cannot be
revised at all: asking them again would relaunch the schedule's prompt
as an owner run, with the chat's model and effort instead of its own.
"""

import logging
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect, initialize_database

logger = logging.getLogger(__name__)

#: The row a revision targets: its rowid in the chat's insert order, its
#: wire id, role, the run it belongs to, its kind, and that run's
#: schedule when the turn is a scheduled one.
type _TargetRow = tuple[int, str, str, str | None, str | None, str | None]

#: One transcript row, for placing turns as ``list_messages`` places them:
#: rowid, wire id, role, created-at, run id and the run it steered into.
type _TranscriptRow = tuple[int, str, str, str, str | None, str | None]


class ChatBusy(Exception):
    """A queued or running run still owns this chat; nothing was written."""


class MessageNotFound(Exception):
    """No message has this id in this conversation."""


class NotRevisable(Exception):
    """The message is not the kind of turn this revision can cut."""


def revise_message(
    path: Path,
    conversation_id: str,
    message_id: str,
    text: str | None,
    provider: str,
) -> str | None:
    """Cut ``conversation_id`` back to ``message_id`` and start its answer.

    With ``text`` the owner's message is replaced and everything after it is
    deleted. Without it the turn is asked again: an owner message keeps its
    text and loses its reply and later turns, and a reply is deleted with
    everything after it, leaving the owner turn it answered.

    Returns the new run's id, or ``None`` when the chat does not exist.
    Raises ``ChatBusy`` while a run is in flight, ``MessageNotFound`` for an
    id this chat does not have and ``NotRevisable`` for a turn this kind of
    revision cannot cut.
    """
    initialize_database(path)
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        mode = _conversation_mode(db, conversation_id)
        if mode is None:
            return None
        if _has_run_in_flight(db, conversation_id):
            raise ChatBusy("this chat has a reply in flight")
        target = _target(db, conversation_id, message_id)
        if target is None:
            raise MessageNotFound(message_id)
        owner_id, cut_ids = _cut(db, conversation_id, target, text)
        _delete(db, cut_ids)
        if text is not None:
            _replace_text(db, message_id, text)
        run_id = uuid4().hex
        db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, approval_mode, provider)"
            " VALUES (?, ?, 'queued', ?, ?, ?)",
            (run_id, conversation_id, datetime.now(UTC).isoformat(), mode, provider),
        )
        db.execute("UPDATE messages SET run_id = ? WHERE id = ?", (run_id, owner_id))
    logger.info(
        "message_revised",
        extra={
            "conversation_id": conversation_id,
            "message_id": message_id,
            "run_id": run_id,
            "kind": "edit" if text is not None else "again",
        },
    )
    return run_id


def _conversation_mode(db: sqlite3.Connection, conversation_id: str) -> ApprovalMode | None:
    """The chat's approval mode, or ``None`` when the chat is gone."""
    row = cast(
        "tuple[ApprovalMode] | None",
        db.execute(
            "SELECT approval_mode FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone(),
    )
    return None if row is None else row[0]


def _has_run_in_flight(db: sqlite3.Connection, conversation_id: str) -> bool:
    row = db.execute(
        "SELECT 1 FROM runs WHERE conversation_id = ? AND status IN ('queued', 'running')",
        (conversation_id,),
    ).fetchone()
    return row is not None


def _target(db: sqlite3.Connection, conversation_id: str, message_id: str) -> _TargetRow | None:
    return cast(
        "_TargetRow | None",
        db.execute(
            "SELECT m.rowid, m.id, m.role, m.run_id, m.kind, r.schedule_id"
            " FROM messages m LEFT JOIN runs r ON r.id = m.run_id"
            " WHERE m.id = ? AND m.conversation_id = ?",
            (message_id, conversation_id),
        ).fetchone(),
    )


def _cut(
    db: sqlite3.Connection, conversation_id: str, target: _TargetRow, text: str | None
) -> tuple[str, tuple[str, ...]]:
    """The owner message the new run belongs to, and the ids the cut deletes.

    An owner message is kept, so everything after it in transcript order
    goes: its reply and every later turn, including a scheduled turn
    that queued behind it and was inserted before its reply. A reply
    goes with the turns after it, and the answer is asked again for
    the owner message it answered, resolved through their shared run.
    """
    rowid, message_id, role, run_id, kind, schedule_id = target
    if kind == "scheduled_event" or schedule_id is not None:
        raise NotRevisable("a scheduled message cannot be edited or asked again")
    if text is not None and role != "user":
        raise NotRevisable("only your own message can be edited")
    transcript = _transcript_ids(db, conversation_id)
    if role == "user":
        return message_id, tuple(transcript[transcript.index(message_id) + 1 :])
    owner = _owner_of_reply(db, conversation_id, rowid, run_id)
    if owner is None:
        raise NotRevisable("there is no message to ask again")
    return owner, tuple(transcript[transcript.index(message_id) :])


def _owner_of_reply(
    db: sqlite3.Connection, conversation_id: str, rowid: int, run_id: str | None
) -> str | None:
    """The owner message a reply answered.

    A linked reply names its run, and that run's user message is the
    turn, wherever other turns were inserted around it. Only an
    unlinked reply (stored before replies carried their run) falls
    back to the nearest owner message above it in insert order.
    """
    if run_id is None:
        return _owner_before(db, conversation_id, rowid)
    row = cast(
        "tuple[str] | None",
        db.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND role = 'user' AND run_id = ?",
            (conversation_id, run_id),
        ).fetchone(),
    )
    return None if row is None else row[0]


def _owner_before(db: sqlite3.Connection, conversation_id: str, rowid: int) -> str | None:
    """The nearest owner message above ``rowid``, for an unlinked reply."""
    row = cast(
        "tuple[str] | None",
        db.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND role = 'user'"
            " AND rowid < ? ORDER BY rowid DESC LIMIT 1",
            (conversation_id, rowid),
        ).fetchone(),
    )
    return None if row is None else row[0]


def _transcript_ids(db: sqlite3.Connection, conversation_id: str) -> list[str]:
    """The chat's message ids in transcript order.

    The placement ``ConversationStore.list_messages`` shows the owner:
    unlinked messages first in creation order, then each linked turn
    by its owner message's row, a steered message between the turn it
    joined and that turn's reply. The cut follows this order, so a
    turn inserted early but placed late is cut with the later turns.
    """
    rows = cast(
        "list[_TranscriptRow]",
        db.execute(
            "SELECT m.rowid, m.id, m.role, m.created_at, m.run_id, r.steered_into"
            " FROM messages m LEFT JOIN runs r ON r.id = m.run_id"
            " WHERE m.conversation_id = ? ORDER BY m.created_at, m.id",
            (conversation_id,),
        ).fetchall(),
    )
    owner_row = {row[4]: row[0] for row in rows if row[2] == "user" and row[4] is not None}

    def placement(row: _TranscriptRow) -> tuple[int, str, str, int, int]:
        if row[5] is not None and row[5] in owner_row:
            return (1, "", "", owner_row[row[5]], 1)
        owner = owner_row.get(row[4]) if row[4] is not None else None
        if owner is None:
            return (0, row[3], row[1], 0, 0)
        return (1, "", "", owner, 2 if row[2] != "user" else 0)

    return [row[1] for row in sorted(rows, key=placement)]


def _delete(db: sqlite3.Connection, message_ids: tuple[str, ...]) -> None:
    if message_ids:
        placeholders = ", ".join("?" for _ in message_ids)
        db.execute(f"DELETE FROM messages WHERE id IN ({placeholders})", message_ids)


def _replace_text(db: sqlite3.Connection, message_id: str, text: str) -> None:
    folded, turkish = search_keys(text)
    db.execute(
        "UPDATE messages SET text = ?, search_text = ?, search_text_tr = ? WHERE id = ?",
        (text, folded, turkish, message_id),
    )
