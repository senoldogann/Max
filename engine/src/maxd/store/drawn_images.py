"""Pictures Max drew for a reply, kept as attachments of that reply (task 331).

``generate_image`` stores its PNG here while the run works: one attachment
row naming the run that drew it, unclaimed, and the file under the same
``attachments/<id>`` as an upload. The run's reply claims every row its run
drew (:func:`claim_drawn`) inside the transaction that writes the reply, so
the picture arrives with the reply or not at all. A run that drew pictures
gets a reply whatever its text, even when it fails or is stopped
(:mod:`maxd.store.run_reply`), so the owner always sees them. The attachment
sweep never takes a drawn row while its run is in flight.

A device can never claim a drawn row (``unclaimed_rows`` reads only rows no
run drew), so a picture cannot move into another message.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import cast
from uuid import uuid4

from maxd.attachments.limits import MAX_MESSAGE_BYTES, MAX_PER_MESSAGE, MAX_STORED_BYTES
from maxd.store.attachment_files import publish_bytes
from maxd.store.attachments import AttachmentCapacity, ConversationMissing
from maxd.store.db import connect_existing

#: The name a drawn picture carries, as an upload carries its file's name.
DRAWN_NAME = "drawing.png"


class DrawnLimit(Exception):
    """The run already drew as many pictures as one reply carries."""


class DrawnBytesLimit(Exception):
    """The picture would take the run's pictures past one message's byte total."""


@dataclass(frozen=True, slots=True)
class DrawnPicture:
    """One rendered PNG and its size, ready to store."""

    data: bytes
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class DrawnImageStore:
    """Drawn pictures under ``root``, their rows in ``database_path``."""

    database_path: Path
    root: Path

    def save(
        self,
        run_id: str,
        conversation_id: str,
        picture: DrawnPicture,
        now: datetime,
    ) -> str:
        """Store the picture for the run's reply and return its attachment id.

        Raises :class:`ConversationMissing` when the chat is gone,
        :class:`DrawnLimit` when the run already drew as many pictures as a
        message carries, :class:`DrawnBytesLimit` when this one would take
        them past a message's byte total, and :class:`AttachmentCapacity` when the
        attachments are full.
        """
        key = str(uuid4())
        temporary = publish_bytes(self.root, picture.data)
        try:
            with closing(connect_existing(self.database_path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                _insert(
                    db, key, run_id, conversation_id, picture, sha256(picture.data).hexdigest(), now
                )
                temporary.replace(self.root / key)
        finally:
            temporary.unlink(missing_ok=True)
        return key


def _insert(
    db: sqlite3.Connection,
    key: str,
    run_id: str,
    conversation_id: str,
    picture: DrawnPicture,
    digest: str,
    now: datetime,
) -> None:
    if (
        db.execute("SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        is None
    ):
        raise ConversationMissing
    drawn, drawn_bytes = cast(
        "tuple[int, int]",
        db.execute(
            "SELECT COUNT(*), COALESCE(SUM(byte_size), 0) FROM attachments WHERE run_id = ?",
            (run_id,),
        ).fetchone(),
    )
    if drawn >= MAX_PER_MESSAGE:
        raise DrawnLimit
    # The reply carries every picture its run drew, so they share one
    # message's byte total, as uploads do (review-526-r1).
    if drawn_bytes + len(picture.data) > MAX_MESSAGE_BYTES:
        raise DrawnBytesLimit
    stored = int(db.execute("SELECT COALESCE(SUM(byte_size), 0) FROM attachments").fetchone()[0])
    if stored + len(picture.data) > MAX_STORED_BYTES:
        raise AttachmentCapacity(stored, MAX_STORED_BYTES)
    db.execute(
        "INSERT INTO attachments (id, conversation_id, message_id, kind, name, media_type,"
        " byte_size, sha256, width, height, page_count, created_at, run_id)"
        " VALUES (?, ?, NULL, 'image', ?, 'image/png', ?, ?, ?, ?, NULL, ?, ?)",
        (
            key,
            conversation_id,
            DRAWN_NAME,
            len(picture.data),
            digest,
            picture.width,
            picture.height,
            now.isoformat(),
            run_id,
        ),
    )


def claim_drawn(db: sqlite3.Connection, run_id: str, message_id: str) -> None:
    """Give the reply ``message_id`` every picture its run drew; inside the reply's transaction."""
    db.execute(
        "UPDATE attachments SET message_id = ? WHERE run_id = ? AND message_id IS NULL",
        (message_id, run_id),
    )


def drew_unclaimed(db: sqlite3.Connection, run_id: str) -> bool:
    """Whether the run drew a picture no message has claimed yet."""
    return (
        db.execute(
            "SELECT 1 FROM attachments WHERE run_id = ? AND message_id IS NULL LIMIT 1", (run_id,)
        ).fetchone()
        is not None
    )
