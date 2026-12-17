"""Transcript order and reply-owner lookup for message revision."""

import sqlite3
from typing import cast

from maxd.store.run_resume import resume_origins_in, resume_root
from maxd.store.transcript_order import Link, interleave

#: One transcript row, for placing turns as ``list_messages`` places them:
#: rowid, wire id, role, created-at, run id and the run it steered into.
type _TranscriptRow = tuple[int, str, str, str, str | None, str | None]


def owner_of_reply(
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
    answered = resume_root(resume_origins_in(db, conversation_id), run_id)
    row = cast(
        "tuple[str] | None",
        db.execute(
            "SELECT id FROM messages WHERE conversation_id = ? AND role = 'user' AND run_id = ?",
            (conversation_id, answered),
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


def transcript_ids(db: sqlite3.Connection, conversation_id: str) -> list[str]:
    """The chat's message ids in transcript order.

    The placement ``ConversationStore.list_messages`` shows the owner:
    each linked turn by its owner message's row, unlinked messages
    among them by creation time (task 735), a steered message between the turn it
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
    origins = resume_origins_in(db, conversation_id)

    def placement(row: _TranscriptRow) -> Link:
        if row[5] is not None and row[5] in owner_row:
            return (owner_row[row[5]], 1)
        answering = resume_root(origins, row[4]) if row[4] is not None else None
        owner = owner_row.get(answering) if answering is not None else None
        if owner is None:
            return None
        return (owner, 2 if row[2] != "user" else 0)

    owner_stamps = {row[0]: (row[3], row[1]) for row in rows if row[2] == "user"}
    ordered = interleave(rows, placement, lambda row: (row[3], row[1]), owner_stamps)
    return [row[1] for row in ordered]
