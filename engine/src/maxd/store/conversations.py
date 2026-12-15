"""Conversations and their messages."""

import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_rows import (
    LEGACY_SCHEDULED_TITLE,
    Conversation,
    ConversationKind,
    ConversationOrigin,
    ConversationRow,
    ConversationSummary,
    ConversationTitleKind,
    EngineTitleKind,
    Message,
    MessageRow,
    has_messages,
    insert_conversation,
    row_to_conversation,
    row_to_message,
    summary_from_row,
    summary_rows,
)
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect, initialize_database
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof

__all__ = [
    "LEGACY_SCHEDULED_TITLE",
    "Conversation",
    "ConversationKind",
    "ConversationOrigin",
    "ConversationStore",
    "ConversationSummary",
    "ConversationTitleKind",
    "EngineTitleKind",
    "Message",
]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex


@dataclass(frozen=True, slots=True)
class ConversationStore:
    """The conversations and messages tables in the engine SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        """Create the store and apply migrations if needed."""
        initialize_database(self.database_path)

    def create_conversation(self, title: str | None) -> Conversation:
        """Create an owner conversation with owner text, not an engine label."""
        self.initialize()
        conversation = Conversation(
            id=_new_id(),
            title=title,
            created_at=_utc_now(),
            approval_mode="full_auto",
            kind="chat",
            title_kind="literal",
        )
        with closing(connect(self.database_path)) as connection, connection:
            insert_conversation(connection, conversation)
        return conversation

    def engine_conversation(self, title: str, title_kind: EngineTitleKind) -> Conversation:
        """The one engine conversation for a job kind, created on first use.

        Each engine job kind reuses its conversation instead of opening a
        new chat per pass; the job's prompt never carries the earlier
        passes' history, so reuse changes nothing the model sees. The
        select and the insert share one immediate transaction, so two
        passes starting together still get one conversation. The oldest
        matching row wins when a store from before migration 23 holds
        several; the rest stay readable by id, out of the chat list.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = cast(
                "ConversationRow | None",
                connection.execute(
                    "SELECT id, title, created_at, approval_mode, kind, title_kind"
                    " FROM conversations WHERE kind = 'engine' AND title_kind = ?"
                    " ORDER BY created_at, id LIMIT 1",
                    (title_kind,),
                ).fetchone(),
            )
            if row is not None:
                return row_to_conversation(row)
            conversation = Conversation(
                id=_new_id(),
                title=title,
                created_at=_utc_now(),
                approval_mode="full_auto",
                kind="engine",
                title_kind=title_kind,
            )
            insert_conversation(connection, conversation)
            return conversation

    def list_conversations(self, query: str | None) -> list[ConversationSummary]:
        """List or search conversations, pinned first, then newest activity.

        Conversations with no messages are not listed: they are chats the
        owner opened but never sent in, including ones an older client
        created on opening. Engine conversations are not listed either;
        their Activity rows open them by id.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            # A chat the owner opened but never sent in has nothing to
            # show, and the apps create one on the first send. A single
            # conversation still reads back whole, so a rename or a message
            # list never 404s on an empty chat.
            rows = summary_rows(connection, query, None)
            return [summary_from_row(row) for row in rows if has_messages(row)]

    def set_pinned(self, conversation_id: str, pinned: bool) -> ConversationSummary | None:
        """Pin a listed chat without changing its last activity or approval mode."""
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            changed = connection.execute(
                "UPDATE conversations SET pinned = ? WHERE id = ? AND kind != 'engine'",
                (int(pinned), conversation_id),
            ).rowcount
            return (
                summary_from_row(summary_rows(connection, None, conversation_id)[0])
                if changed
                else None
            )

    def get_conversation_summary(self, conversation_id: str) -> ConversationSummary | None:
        """Return one conversation as the list shows it, even with no messages yet."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = summary_rows(connection, None, conversation_id)
        return summary_from_row(rows[0]) if rows else None

    def update_conversation(
        self, conversation_id: str, title: str | None, approval_mode: ApprovalMode | None
    ) -> ConversationSummary | None:
        """Change the name and/or approval mode; ``None`` keeps the current value.

        Neither change touches the conversation's activity time. A
        loosening is refused here, not only in the API layer, so no
        caller can widen the mode without the device proof a later
        method carries.
        """
        return self.update_conversation_with_proof(conversation_id, title, approval_mode, None)

    def update_conversation_with_proof(
        self,
        conversation_id: str,
        title: str | None,
        approval_mode: ApprovalMode | None,
        proof: DeviceProof | None,
    ) -> ConversationSummary | None:
        """Change the name and/or approval mode, proving a loosening.

        Ask Risky to Full Auto is a loosening (``docs/device-proof.md``
        section 4): it needs a valid proof, and a loosening PATCH carries
        no other change. Anything else applies as before, and a proof
        attached to a non-loosening change is ignored, never consumed.
        The check, the challenge consumption and the write share one
        BEGIN IMMEDIATE transaction, so any failure writes nothing.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = cast(
                "tuple[ApprovalMode] | None",
                connection.execute(
                    "SELECT approval_mode FROM conversations WHERE id = ?",
                    (conversation_id,),
                ).fetchone(),
            )
            if row is None:
                return None
            current = row[0]
            new_mode = approval_mode if approval_mode is not None else current
            if current == "ask_risky" and new_mode == "full_auto":
                if title is not None:
                    raise ValueError("a loosening changes only the approval mode")
                if proof is None:
                    raise DeviceProofError("loosening needs device proof")
                verify_and_consume_proof(
                    connection,
                    proof,
                    f"conversation:{conversation_id}",
                    current,
                    new_mode,
                    "none",
                    "conversation_mode",
                )
            folded, turkish = search_keys(title) if title is not None else (None, None)
            changed = connection.execute(
                "UPDATE conversations SET title = coalesce(?, title),"
                " title_search = coalesce(?, title_search),"
                " title_search_tr = coalesce(?, title_search_tr),"
                " title_kind = CASE WHEN ? IS NULL THEN title_kind ELSE 'literal' END,"
                " approval_mode = coalesce(?, approval_mode) WHERE id = ?",
                (title, folded, turkish, title, approval_mode, conversation_id),
            ).rowcount
            return (
                summary_from_row(summary_rows(connection, None, conversation_id)[0])
                if changed
                else None
            )

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        """Return one conversation, or ``None`` when it does not exist."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "ConversationRow | None",
                connection.execute(
                    "SELECT id, title, created_at, approval_mode, kind, title_kind"
                    " FROM conversations WHERE id = ?",
                    (conversation_id,),
                ).fetchone(),
            )
        return None if row is None else row_to_conversation(row)

    def add_message(
        self,
        conversation_id: str,
        role: str,
        text: str,
        *,
        items_json: str | None = None,
        items_schema: int | None = None,
    ) -> Message:
        """Append a message to a conversation and return it.

        ``items_json`` carries the typed items of an assistant reply; both
        item fields stay null for every other message.
        """
        self.initialize()
        message = Message(
            id=_new_id(),
            conversation_id=conversation_id,
            role=role,
            text=text,
            created_at=_utc_now(),
            items_json=items_json,
            items_schema=items_schema,
        )
        with closing(connect(self.database_path)) as connection, connection:
            folded, turkish = search_keys(text)
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at,"
                " search_text, search_text_tr, items_json, items_schema)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    message.id,
                    message.conversation_id,
                    message.role,
                    message.text,
                    message.created_at,
                    folded,
                    turkish,
                    items_json,
                    items_schema,
                ),
            )
        return message

    def list_messages(self, conversation_id: str) -> list[Message]:
        """Place each linked reply directly after its owner message.

        The index serves the read in creation order; the linked-reply
        placement is a sort over this conversation's rows only, where
        the self-join it replaces scanned and sorted the whole table.
        Unlinked messages come first in creation order, then each
        linked pair by its owner message's row, owner before reply. A
        resume run's reply (task 333) has no owner message of its own; it
        places after the original run's owner message, whose place it
        takes.
        """
        self.initialize()
        with closing(connect(self.database_path)) as db:
            rows = cast(
                "list[MessageRow]",
                db.execute(
                    "SELECT m.id, m.conversation_id, m.role, m.text, m.created_at, m.run_id,"
                    " r.status, coalesce(r.chat_started, 0), m.rowid, m.items_json,"
                    " m.items_schema, m.tool_digest, m.kind, r.steered_into, m.reply_to_message_id,"
                    " m.reply_to_item_id, m.reply_to_option_id, m.origin FROM messages m"
                    " LEFT JOIN runs r ON r.id = m.run_id"
                    " WHERE m.conversation_id = ? ORDER BY m.created_at, m.id",
                    (conversation_id,),
                ).fetchall(),
            )
            resume_links = dict(
                cast(
                    "list[tuple[str, str]]",
                    db.execute(
                        "SELECT rr.new_run_id, rr.original_run_id FROM run_resumes rr"
                        " JOIN runs r ON r.id = rr.new_run_id"
                        " WHERE r.conversation_id = ? AND rr.new_run_id IS NOT NULL",
                        (conversation_id,),
                    ).fetchall(),
                )
            )
        owner_row = {row[5]: row[8] for row in rows if row[2] == "user" and row[5] is not None}

        def answering_run(run_id: str | None) -> str | None:
            # A resume reply answers the original run's owner message,
            # through a chain of resumes if it came to that.
            seen: set[str] = set()
            while run_id is not None and run_id in resume_links and run_id not in seen:
                seen.add(run_id)
                run_id = resume_links[run_id]
            return run_id

        def placement(row: MessageRow) -> tuple[int, str, str, int, int]:
            # A steered owner message (task 340) sits between the message
            # that started the run it joined and that run's reply, which
            # answers it too; the stable sort keeps several in send order.
            if row[13] is not None and row[13] in owner_row:
                return (1, "", "", owner_row[row[13]], 1)
            answering = answering_run(row[5])
            owner = owner_row.get(answering) if answering is not None else None
            if owner is None:
                return (0, row[4], row[0], 0, 0)
            return (1, "", "", owner, 2 if row[2] != "user" else 0)

        return [row_to_message(row) for row in sorted(rows, key=placement)]
