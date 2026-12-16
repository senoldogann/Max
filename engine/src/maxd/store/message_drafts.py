"""Message drafts Max saved for the owner to send (task 866).

A draft is a row with its recipient, text and status. The card's Send
action goes through the gated ``messages_send`` path; Edit changes the
text while the draft is pending; Discard closes it without sending.
Cutting the turn that saved a draft (an edit or ask-again) deletes its
pending draft in the same transaction, so no draft outlives its card.
"""

import hashlib
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from maxd.rich_items import MessageDraftItem, decode_items
from maxd.store.db import connect, initialize_database
from maxd.store.run_resume import resume_origins_in, resume_root

DraftStatus = Literal["pending", "sent", "discarded"]
type DraftAction = Literal["sending", "pending", "discarded"]
type SendOutcome = Literal["pending", "sent", "delivery_unknown"]
type StoredStatus = DraftStatus | Literal["sending", "delivery_unknown"]


class DraftConflict(Exception):
    """The owner turn or the draft is no longer actionable."""


@dataclass(frozen=True, slots=True)
class MessageDraft:
    id: str
    conversation_id: str
    run_id: str
    recipient: str
    text: str
    status: StoredStatus
    created_at: datetime
    updated_at: datetime


def draft_revision(draft: MessageDraft) -> str:
    """The opaque revision binding a card's send to recipient, text and stamp."""
    payload = f"{draft.recipient}\0{draft.text}\0{draft.updated_at.isoformat()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _read(db: sqlite3.Connection, draft_id: str) -> MessageDraft | None:
    row = cast(
        "tuple[str, str, str, str, str, str, str, str] | None",
        db.execute(
            "SELECT id, conversation_id, run_id, recipient, text, status,"
            " created_at, updated_at FROM message_drafts WHERE id = ?",
            (draft_id,),
        ).fetchone(),
    )
    if row is None:
        return None
    return MessageDraft(
        id=row[0],
        conversation_id=row[1],
        run_id=row[2],
        recipient=row[3],
        text=row[4],
        status=cast(StoredStatus, row[5]),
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
            return _read(connection, draft_id)

    def admit(
        self,
        draft_id: str,
        action: DraftAction,
        text: str | None,
        claim: str | None,
        *,
        revision: str | None = None,
    ) -> MessageDraft | None:
        """Commit a card edit, discard or exclusive send claim before any delivery."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            draft = _read(db, draft_id)
            if draft is None:
                return None
            if draft.status != "pending":
                raise DraftConflict(f"draft_{draft.status}")
            if not _retained(db, draft):
                raise DraftConflict("draft_stale")
            if action == "sending" and revision != draft_revision(draft):
                raise DraftConflict("draft_changed")
            db.execute(
                "UPDATE message_drafts SET text = COALESCE(?, text), updated_at = ?,"
                " status = ?, claim = ? WHERE id = ?",
                (text, datetime.now(UTC).isoformat(), action, claim, draft_id),
            )
            return _read(db, draft_id)

    def settle(self, draft_id: str, claim: str, outcome: SendOutcome) -> bool:
        with closing(connect(self.database_path)) as db, db:
            changed = db.execute(
                "UPDATE message_drafts SET status = ?, updated_at = ?, claim = NULL"
                " WHERE id = ? AND status = 'sending' AND claim = ?",
                (outcome, datetime.now(UTC).isoformat(), draft_id, claim),
            )
            return changed.rowcount == 1

    def interrupt_sends(self) -> None:
        """Before serving on startup: a crash is not proof Messages refused the send."""
        with closing(connect(self.database_path)) as db, db:
            db.execute(
                "UPDATE message_drafts SET status = 'delivery_unknown', claim = NULL"
                " WHERE status = 'sending'"
            )


def _retained(db: sqlite3.Connection, draft: MessageDraft) -> bool:
    origins = resume_origins_in(db, draft.conversation_id)
    root = resume_root(origins, draft.run_id)
    if root in origins:
        return False
    rows = cast(
        "list[tuple[str | None, int | None]]",
        db.execute(
            "SELECT reply.items_json, reply.items_schema FROM conversations c"
            " JOIN runs r ON r.conversation_id = c.id AND r.id = ?"
            " JOIN messages reply ON reply.conversation_id = c.id AND reply.run_id = r.id"
            " JOIN runs root ON root.conversation_id = c.id AND root.id = ?"
            " JOIN messages owner ON owner.conversation_id = c.id AND owner.run_id = root.id"
            " WHERE c.id = ? AND owner.role = 'user' AND owner.kind IS NULL"
            " AND root.kind = 'chat' AND r.kind = 'chat' AND reply.role = 'assistant'",
            (draft.run_id, root, draft.conversation_id),
        ).fetchall(),
    )
    return any(
        isinstance(item, MessageDraftItem) and item.id == draft.id and item.to == [draft.recipient]
        for raw, schema in rows
        for item in decode_items(raw, schema) or ()
    )


def cuts_sending_draft(db: sqlite3.Connection, chat: str, ids: tuple[str, ...]) -> bool:
    """Check both the card and the owner whose run a revision would reassign."""
    sends = cast(
        "list[tuple[str]]",
        db.execute(
            "SELECT run_id FROM message_drafts WHERE status = 'sending' AND conversation_id = ?",
            (chat,),
        ).fetchall(),
    )
    if not sends:
        return False
    origins = resume_origins_in(db, chat)
    cut = {
        row[0]
        for row in db.execute(
            "SELECT run_id FROM messages WHERE conversation_id = ?"
            f" AND id IN ({','.join('?' for _ in ids)})",
            (chat, *ids),
        )
    }
    return any(run in cut or resume_root(origins, run) in cut for (run,) in sends)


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
