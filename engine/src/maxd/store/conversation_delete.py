"""Deleting a conversation and everything that belongs to it."""

import logging
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal, cast

from maxd.attachments.thumbnails import clear_thumbnails
from maxd.store.db import connect, initialize_database
from maxd.store.media import card_media_ids, delete_orphaned_media, feed_media_ids
from maxd.store.run_wake import notify_run_changed

logger = logging.getLogger(__name__)

#: How a delete ended: the chat is gone, it never existed, or a queued or
#: running run refused it and nothing was deleted.
DeleteConversationResult = Literal["deleted", "missing", "active"]

#: Every row that names the conversation or one of its runs, children
#: first so no foreign key is left dangling. ``messages.run_id`` references
#: ``runs``, so messages go before runs. Secret cards reference runs
#: too and go with approvals. Attachments belong to the chat and
#: reference its messages, so they go before those. Activity and Feed rows are
#: read from runs, so they go with them. A schedule does reference a
#: conversation now: its home pointer (``schedules.conversation_id``,
#: task 566) is ``ON DELETE SET NULL``, so deleting a home chat leaves
#: the schedule homeless and its next run creates a fresh dedicated
#: chat; the delete still refuses a queued or running run. Goals, ideas
#: and problem reports do not reference a conversation by key.
_DELETES: tuple[str, ...] = (
    "DELETE FROM run_resumes WHERE original_run_id IN"
    " (SELECT id FROM runs WHERE conversation_id = ?)"
    " OR new_run_id IN (SELECT id FROM runs WHERE conversation_id = ?)",
    "DELETE FROM approvals WHERE run_id IN (SELECT id FROM runs WHERE conversation_id = ?)",
    # Secret cards in any end state, expired on a stop included (task 737).
    "DELETE FROM secret_requests WHERE run_id IN (SELECT id FROM runs WHERE conversation_id = ?)",
    "DELETE FROM run_events WHERE run_id IN (SELECT id FROM runs WHERE conversation_id = ?)",
    "DELETE FROM attachments WHERE conversation_id = ?",
    # Mail drafts the chat saved, and the replies routed to it (task 612).
    "DELETE FROM mail_draft_replies WHERE draft_id IN"
    " (SELECT id FROM mail_drafts WHERE conversation_id = ?)",
    "DELETE FROM mail_drafts WHERE conversation_id = ?",
    "DELETE FROM message_drafts WHERE conversation_id = ?",
    "DELETE FROM messages WHERE conversation_id = ?",
    "DELETE FROM live_activities WHERE run_id IN (SELECT id FROM runs WHERE conversation_id = ?)",
    "DELETE FROM runs WHERE conversation_id = ?",
    "DELETE FROM conversations WHERE id = ?",
)


def _ids(connection: sqlite3.Connection, query: str, conversation_id: str) -> list[str]:
    """The first column of ``query``'s rows for one conversation."""
    rows = cast("list[tuple[str]]", connection.execute(query, (conversation_id,)).fetchall())
    return [row[0] for row in rows]


def _orphaned_media_files(connection: sqlite3.Connection, conversation_id: str) -> list[str]:
    """Delete the pictures only this conversation's cards or Feed runs reference.

    Runs inside the delete transaction, before the messages go: the
    ids this chat's cards and present runs name, minus every id another
    chat's cards or Feed runs still name, lose their ``media`` rows here;
    the file names come back for unlinking after the commit, as
    attachments do (the shared scan and safety checks live in
    ``maxd.store.media``).
    """
    own = card_media_ids(
        row[0]
        for row in connection.execute(
            "SELECT items_json FROM messages WHERE conversation_id = ? AND items_json IS NOT NULL",
            (conversation_id,),
        ).fetchall()
    ) | feed_media_ids(connection, conversation_id=conversation_id)
    return delete_orphaned_media(connection, own, exclude_conversation=conversation_id)


def delete_conversation(
    database_path: Path,
    attachments_root: Path,
    conversation_id: str,
    media_root: Path | None = None,
) -> DeleteConversationResult:
    """Delete a conversation in one transaction: its approvals, run
    events, messages and runs go with it, so no row is left referencing
    the chat or its runs. A stored card or Feed picture (task 626, 928)
    only this chat's cards or runs referenced loses its row in the same
    transaction and its file under ``media_root`` after the commit;
    without a root the row still goes and the media store's orphan sweep
    takes the file.

    A chat with a queued or running run is refused (``active``) and the
    client stops the run first. The check runs inside the same
    ``BEGIN IMMEDIATE`` transaction as the deletes, and accepting a chat
    message takes the same write lock, so a run queued after the check
    cannot slip in: it either lands first and refuses the delete, or
    finds no conversation and is refused itself.

    After the commit every SSE reader still waiting on one of the
    deleted runs is woken; it finds no run and ends its stream.
    """
    initialize_database(database_path)
    with closing(connect(database_path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        exists = connection.execute(
            "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
        if exists is None:
            return "missing"
        active = connection.execute(
            "SELECT 1 FROM runs WHERE conversation_id = ? AND status IN ('queued', 'running')"
            " UNION ALL SELECT 1 FROM message_drafts"
            " WHERE conversation_id = ? AND status = 'sending'",
            (conversation_id, conversation_id),
        ).fetchone()
        if active is not None:
            return "active"
        run_ids = _ids(connection, "SELECT id FROM runs WHERE conversation_id = ?", conversation_id)
        attachment_ids = _ids(
            connection, "SELECT id FROM attachments WHERE conversation_id = ?", conversation_id
        )
        media_files = _orphaned_media_files(connection, conversation_id)
        for statement in _DELETES:
            connection.execute(statement, (conversation_id,) * statement.count("?"))
    for run_id in run_ids:
        notify_run_changed(database_path, run_id)
    for attachment_id in attachment_ids:
        (attachments_root / attachment_id).unlink(missing_ok=True)
        clear_thumbnails(attachments_root, attachment_id)
    if media_root is not None:
        for name in media_files:
            (media_root / name).unlink(missing_ok=True)
    logger.info(
        "conversation_deleted",
        extra={"conversation_id": conversation_id, "runs": len(run_ids)},
    )
    return "deleted"
