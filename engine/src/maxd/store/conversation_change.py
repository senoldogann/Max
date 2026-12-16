"""The derived change token behind the live-update poll."""

from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.store.db import connect, initialize_database

# One statement, every part answered from a covering index: the message
# count and newest rowid from messages_conversation_created, the run total
# from runs_conversation_created, the queued and running counts from
# runs_status_conversation. The terminal count is the rest of the total.
CHANGE_QUERY = (
    "SELECT"
    " (SELECT count(*) FROM messages WHERE conversation_id = c.id),"
    " (SELECT coalesce(max(rowid), 0) FROM messages WHERE conversation_id = c.id),"
    " (SELECT count(*) FROM runs WHERE conversation_id = c.id),"
    " (SELECT count(*) FROM runs WHERE status = 'queued' AND conversation_id = c.id),"
    " (SELECT count(*) FROM runs WHERE status = 'running' AND conversation_id = c.id)"
    " FROM conversations AS c WHERE c.id = ?"
)


def conversation_change_token(database_path: Path, conversation_id: str) -> str | None:
    """An opaque token that moves on every visible change, or ``None``.

    Derived from the rows themselves, so no writer has to remember to
    bump anything. New messages move the count and newest rowid. Editing
    or asking again can keep the owner's id and cut the tail, but also
    inserts a fresh run in the same transaction. Runs are inserted ``queued`` and
    only move forward (``queued`` to ``running`` to a terminal status,
    or ``queued`` straight to a terminal one), so every insert and every
    transition changes the total or the queued or running count. ``None``
    when the conversation does not exist, which the route answers as 404
    so a client stops polling a deleted chat. Clients only compare
    tokens for equality; the shape is not API.
    """
    initialize_database(database_path)
    with closing(connect(database_path)) as connection:
        row = cast(
            "tuple[int, int, int, int, int] | None",
            connection.execute(CHANGE_QUERY, (conversation_id,)).fetchone(),
        )
    if row is None:
        return None
    messages, newest, runs, queued, running = row
    return f"m{messages}.{newest}:r{runs}.{queued}.{running}"
