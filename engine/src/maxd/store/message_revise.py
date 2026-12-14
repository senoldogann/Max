"""Cutting a chat back to one turn and recording the run that answers it.

Editing an owner message or asking for another answer rewrites the chat
from that turn: every later message is deleted, the cut runs stay in
``runs`` with their events (Activity keeps the record of what Max did),
and one fresh queued run answers the kept turn. Providers receive the
stored history on every run and keep no session between them, so the cut
is the whole of the provider-side reset; nothing else has to be reset.

The cut and the new run share one ``BEGIN IMMEDIATE`` transaction, so a
send accepted meanwhile either refuses this revision or lands after it.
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

#: The row a revision keeps or deletes: its rowid in the chat's insert order,
#: its wire id and its role.
type _TargetRow = tuple[int, str, str]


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
        owner_id, cut_from = _cut(db, conversation_id, target, text)
        _clear_stale_history_summary(db, conversation_id, cut_from, message_id if text else None)
        _delete_from(db, conversation_id, cut_from)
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
            "SELECT rowid, id, role FROM messages WHERE id = ? AND conversation_id = ?",
            (message_id, conversation_id),
        ).fetchone(),
    )


def _cut(
    db: sqlite3.Connection, conversation_id: str, target: _TargetRow, text: str | None
) -> tuple[str, int]:
    """The owner message the new run belongs to, and the rowid the cut keeps.

    An owner message is kept, so the cut starts after it; its reply and every
    later turn go. A reply goes with the turns after it, and the answer is
    asked again for the owner message it answered.
    """
    rowid, message_id, role = target
    if text is not None and role != "user":
        raise NotRevisable("only your own message can be edited")
    if role == "user":
        return message_id, rowid + 1
    owner = _owner_before(db, conversation_id, rowid)
    if owner is None:
        raise NotRevisable("there is no message to ask again")
    return owner, rowid


def _owner_before(db: sqlite3.Connection, conversation_id: str, rowid: int) -> str | None:
    """The nearest owner message above ``rowid``, the turn a reply answered."""
    row = cast(
        "tuple[str] | None",
        db.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND role = 'user'"
            " AND rowid < ? ORDER BY rowid DESC LIMIT 1",
            (conversation_id, rowid),
        ).fetchone(),
    )
    return None if row is None else row[0]


def _delete_from(db: sqlite3.Connection, conversation_id: str, cut_from: int) -> None:
    db.execute(
        "DELETE FROM messages WHERE conversation_id = ? AND rowid >= ?",
        (conversation_id, cut_from),
    )


def _replace_text(db: sqlite3.Connection, message_id: str, text: str) -> None:
    folded, turkish = search_keys(text)
    db.execute(
        "UPDATE messages SET text = ?, search_text = ?, search_text_tr = ? WHERE id = ?",
        (text, folded, turkish, message_id),
    )


def _clear_stale_history_summary(
    db: sqlite3.Connection, conversation_id: str, cut_from: int, edited_id: str | None
) -> None:
    """Drop the folded history summary when the cut reaches into it (task 338).

    The summary covers every turn up to its watermark message. A cut that
    deletes the watermark, or an edit of a message the summary already
    folded, would leave it describing turns that no longer read that way;
    the next run refolds from the kept turns instead.
    """
    row = cast(
        "tuple[str | None] | None",
        db.execute(
            "SELECT history_summary_through FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone(),
    )
    watermark = None if row is None else row[0]
    if watermark is None:
        return
    kept = db.execute(
        "SELECT 1 FROM messages WHERE id = ? AND conversation_id = ? AND rowid < ?",
        (watermark, conversation_id, cut_from),
    ).fetchone()
    if kept is None or watermark == edited_id:
        db.execute(
            "UPDATE conversations SET history_summary = NULL, history_summary_through = NULL"
            " WHERE id = ?",
            (conversation_id,),
        )
