"""Deleting cut messages and unlinking their attachment and media files."""

import logging
import sqlite3
from pathlib import Path
from typing import cast

from maxd.attachments.thumbnails import clear_thumbnails
from maxd.store.media import card_media_ids

logger = logging.getLogger(__name__)


def unlink_attachments(root: Path, attachment_ids: list[str]) -> None:
    """Unlink cut attachment files after the commit, never raising (task 726).

    A failed unlink leaves a file with no row; the upload sweep takes it later.
    The edit and its queued run must still return and dispatch.
    """
    for attachment_id in attachment_ids:
        try:
            (root / attachment_id).unlink(missing_ok=True)
            clear_thumbnails(root, attachment_id)
        except OSError as error:
            logger.warning(
                "attachment_cleanup_failed",
                extra={"attachment_id": attachment_id, "error": str(error)},
            )


def unlink_media(root: Path | None, names: list[str]) -> None:
    """Unlink cut card pictures after the commit, never raising.

    Without a root the rows are gone and the media store's orphan sweep takes
    the files later, as deleting a whole conversation does.
    """
    if root is None:
        return
    for name in names:
        try:
            (root / name).unlink(missing_ok=True)
        except OSError as error:
            logger.warning(
                "media_cleanup_failed",
                extra={"file": name, "error": str(error)},
            )


def cut_media_ids(db: sqlite3.Connection, message_ids: tuple[str, ...]) -> set[str]:
    """The stored card pictures the cut messages name, snapshot before delete."""
    if not message_ids:
        return set()
    placeholders = ", ".join("?" for _ in message_ids)
    rows = db.execute(
        f"SELECT items_json FROM messages WHERE id IN ({placeholders}) AND items_json IS NOT NULL",
        message_ids,
    ).fetchall()
    return card_media_ids(row[0] for row in rows)


def delete_cut_messages(db: sqlite3.Connection, message_ids: tuple[str, ...]) -> list[str]:
    """Delete the cut messages and their attachment rows; return the
    attachment ids whose files the caller unlinks after the commit.

    Attachment rows reference their message, so they go first, in the
    same transaction (the #375 review, t3 message 3740: leaving them
    failed every edit or ask-again above an attached message on the
    foreign key).
    """
    if not message_ids:
        return []
    placeholders = ", ".join("?" for _ in message_ids)
    rows = cast(
        "list[tuple[str]]",
        db.execute(
            f"SELECT id FROM attachments WHERE message_id IN ({placeholders})", message_ids
        ).fetchall(),
    )
    db.execute(f"DELETE FROM attachments WHERE message_id IN ({placeholders})", message_ids)
    db.execute(f"DELETE FROM messages WHERE id IN ({placeholders})", message_ids)
    return [row[0] for row in rows]
