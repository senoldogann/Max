"""Drafts Max saved in Apple Mail, and the replies routed back (task 612).

A row names a draft by its Message-ID and the chat and run that saved
it; the address, the subject and the body stay in Mail. A reply is
posted into the drafting chat once: claiming its Message-ID and adding
the chat message happen in one transaction.
"""

import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.store.conversation_text import search_keys
from maxd.store.db import connect, initialize_database


@dataclass(frozen=True, slots=True)
class PendingDraft:
    id: str
    conversation_id: str
    message_id: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class ReplyNotice:
    """The assistant message a routed reply adds to its chat."""

    text: str
    items_json: str | None
    items_schema: int | None


@dataclass(frozen=True, slots=True)
class MailDraftStore:
    database_path: Path

    def record(self, conversation_id: str, run_id: str, message_id: str) -> None:
        """Remember a saved draft; the same Message-ID twice keeps the first row."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT OR IGNORE INTO mail_drafts"
                " (id, conversation_id, run_id, message_id, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex,
                    conversation_id,
                    run_id,
                    message_id,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def pending(self, since: datetime) -> tuple[PendingDraft, ...]:
        """Drafts saved at or after ``since``, oldest first."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            rows = cast(
                "list[tuple[str, str, str, str]]",
                connection.execute(
                    "SELECT id, conversation_id, message_id, created_at FROM mail_drafts"
                    " WHERE created_at >= ? ORDER BY created_at, id",
                    (since.astimezone(UTC).isoformat(),),
                ).fetchall(),
            )
        return tuple(
            PendingDraft(row[0], row[1], row[2], datetime.fromisoformat(row[3])) for row in rows
        )

    def last_sweep(self) -> datetime | None:
        """The reply sweep's persisted high-water mark, or None before the first."""
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            row = connection.execute(
                "SELECT last_sweep_at FROM mail_reply_mark WHERE id = 1"
            ).fetchone()
        return datetime.fromisoformat(row[0]) if row is not None else None

    def set_last_sweep(self, moment: datetime) -> None:
        """Persist the sweep's high-water mark after a window that completed.

        The mark only moves forward (task 735): a timed-out pass's worker
        thread that finishes late never pulls back a newer pass's mark.
        """
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = cast(
                "tuple[str] | None",
                connection.execute(
                    "SELECT last_sweep_at FROM mail_reply_mark WHERE id = 1"
                ).fetchone(),
            )
            if row is not None and datetime.fromisoformat(row[0]) >= moment:
                return
            connection.execute(
                "INSERT INTO mail_reply_mark (id, last_sweep_at) VALUES (1, ?)"
                " ON CONFLICT(id) DO UPDATE SET last_sweep_at = excluded.last_sweep_at",
                (moment.astimezone(UTC).isoformat(),),
            )

    def deliver(self, draft: PendingDraft, reply_message_id: str, notice: ReplyNotice) -> bool:
        """Post ``notice`` into the draft's chat unless this reply was posted already."""
        initialize_database(self.database_path)
        now = datetime.now(UTC).isoformat()
        folded, turkish = search_keys(notice.text)
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            claimed = connection.execute(
                "INSERT OR IGNORE INTO mail_draft_replies (reply_message_id, draft_id, created_at)"
                " SELECT ?, id, ? FROM mail_drafts WHERE id = ?",
                (reply_message_id, now, draft.id),
            ).rowcount
            if claimed != 1:
                return False
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at,"
                " search_text, search_text_tr, items_json, items_schema)"
                " VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?)",
                (
                    uuid.uuid4().hex,
                    draft.conversation_id,
                    notice.text,
                    now,
                    folded,
                    turkish,
                    notice.items_json,
                    notice.items_schema,
                ),
            )
        return True
