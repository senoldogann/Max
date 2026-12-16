"""Message drafts Max saved for the owner to send (task 866).

A draft is a row with its recipient, text and status. The card's Send
action goes through the gated ``messages_send`` path; Edit changes the
text while the draft is pending; Discard closes it without sending.
Cutting the turn that saved a draft (an edit or ask-again) deletes its
pending draft in the same transaction, so no draft outlives its card.
"""

import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from maxd.store.db import connect, initialize_database

DraftStatus = Literal["pending", "sent", "discarded"]


@dataclass(frozen=True, slots=True)
class MessageDraft:
    id: str
    conversation_id: str
    run_id: str
    recipient: str
    text: str
    status: DraftStatus
    created_at: datetime
    updated_at: datetime


def _draft(row: tuple[str, str, str, str, str, str, str, str]) -> MessageDraft:
    return MessageDraft(
        id=row[0],
        conversation_id=row[1],
        run_id=row[2],
        recipient=row[3],
        text=row[4],
        status=cast(DraftStatus, row[5]),
        created_at=datetime.fromisoformat(row[6]),
        updated_at=datetime.fromisoformat(row[7]),
    )


@dataclass(frozen=True, slots=True)
class MessageDraftStore:
    database_path: Path

    def create(self, conversation_id: str, run_id: str, recipient: str, text: str) -> MessageDraft:
        """Save a new pending draft and return it."""
        initialize_database(self.database_path)
        now = datetime.now(UTC)
        draft = MessageDraft(
            uuid.uuid4().hex, conversation_id, run_id, recipient, text, "pending", now, now
        )
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO message_drafts"
                " (id, conversation_id, run_id, recipient, text, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    draft.id,
                    draft.conversation_id,
                    draft.run_id,
                    draft.recipient,
                    draft.text,
                    draft.status,
                    draft.created_at.isoformat(),
                    draft.updated_at.isoformat(),
                ),
            )
        return draft

    def get(self, draft_id: str) -> MessageDraft | None:
        """One draft by id, or None when it does not exist."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "tuple[str, str, str, str, str, str, str, str] | None",
                connection.execute(
                    "SELECT id, conversation_id, run_id, recipient, text, status,"
                    " created_at, updated_at FROM message_drafts WHERE id = ?",
                    (draft_id,),
                ).fetchone(),
            )
        return _draft(row) if row is not None else None

    def update_text(self, draft_id: str, text: str) -> MessageDraft | None:
        """Change a pending draft's text; None when it is missing or closed."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            changed = connection.execute(
                "UPDATE message_drafts SET text = ?, updated_at = ?"
                " WHERE id = ? AND status = 'pending'",
                (text, datetime.now(UTC).isoformat(), draft_id),
            ).rowcount
        return self.get(draft_id) if changed else None

    def _close(self, draft_id: str, status: Literal["sent", "discarded"]) -> MessageDraft | None:
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            changed = connection.execute(
                "UPDATE message_drafts SET status = ?, updated_at = ?"
                " WHERE id = ? AND status = 'pending'",
                (status, datetime.now(UTC).isoformat(), draft_id),
            ).rowcount
        return self.get(draft_id) if changed else None

    def mark_sent(self, draft_id: str) -> MessageDraft | None:
        """Mark a pending draft sent; None when it is missing or closed."""
        return self._close(draft_id, "sent")

    def discard(self, draft_id: str) -> MessageDraft | None:
        """Close a pending draft without sending; None when missing or closed."""
        return self._close(draft_id, "discarded")


def delete_cut_drafts(
    db: sqlite3.Connection, conversation_id: str, cut_ids: tuple[str, ...], owner_id: str
) -> int:
    """Delete the pending drafts of the runs an edit or ask-again cuts (task 883).

    Called inside the revision's transaction, before the cut messages go:
    follow the same links as resume_root, from each cut run and the kept
    owner's old run down to all their attempts. An interrupted resume
    can save a draft without storing any message (task 896). Returns how
    many rows went.
    """
    message_ids = (*cut_ids, owner_id)
    placeholders = ", ".join("?" for _ in message_ids)
    return db.execute(
        "DELETE FROM message_drafts WHERE status = 'pending' AND conversation_id = ?"
        " AND run_id IN ("
        " WITH RECURSIVE cut_runs(id) AS ("
        " SELECT run_id FROM messages WHERE run_id IS NOT NULL"
        f" AND conversation_id = ? AND id IN ({placeholders})"
        " UNION"
        " SELECT child.id FROM cut_runs parent"
        # SQLite preserves this join order: look up one edge per parent, not all chat runs.
        " CROSS JOIN run_resumes rr ON rr.original_run_id = parent.id"
        " CROSS JOIN runs child ON child.id = rr.new_run_id WHERE child.conversation_id = ?"
        " ) SELECT id FROM cut_runs)",
        (conversation_id, conversation_id, *message_ids, conversation_id),
    ).rowcount
