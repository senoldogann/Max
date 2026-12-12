"""Conversations and their messages."""

import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_rows import (
    Conversation,
    ConversationOrigin,
    ConversationSummary,
    ConversationTitleKind,
    EngineTitleKind,
    has_messages,
    summary,
    summary_rows,
)
from maxd.store.conversation_text import search_keys
from maxd.store.db import connect, initialize_database
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex


@dataclass(frozen=True, slots=True)
class Message:
    """One message row in a conversation."""

    id: str
    conversation_id: str
    role: str
    text: str
    created_at: str
    run_id: str | None = None
    run_status: str | None = None
    run_started: bool = False
    #: The typed items stored with the reply, as JSON, and the envelope
    #: version they were written with. Both null on every plain text message.
    items_json: str | None = None
    items_schema: int | None = None


type _ConversationRow = tuple[
    str, str | None, str, ApprovalMode, ConversationOrigin, ConversationTitleKind
]


def _row_to_conversation(row: _ConversationRow) -> Conversation:
    return Conversation(*row)


type _MessageRow = tuple[
    str, str, str, str, str, str | None, str | None, int, int, str | None, int | None
]


def _row_to_message(row: _MessageRow) -> Message:
    return Message(*row[:6], row[6], bool(row[7]), row[9], row[10])


@dataclass(frozen=True, slots=True)
class ConversationStore:
    """The conversations and messages tables in the engine SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        """Create the store and apply migrations if needed."""
        initialize_database(self.database_path)

    def create_conversation(self, title: str | None) -> Conversation:
        """Create a conversation with owner text, not an engine label."""
        return self._create_conversation(title, "literal")

    def create_engine_conversation(self, title: str, kind: EngineTitleKind) -> Conversation:
        """Store an engine label's provenance alongside the legacy English text."""
        return self._create_conversation(title, kind)

    def _create_conversation(self, title: str | None, kind: ConversationTitleKind) -> Conversation:
        self.initialize()
        conversation = Conversation(
            id=_new_id(),
            title=title,
            created_at=_utc_now(),
            approval_mode="full_auto",
            origin="chat",
            title_kind=kind,
        )
        with closing(connect(self.database_path)) as connection, connection:
            folded, turkish = search_keys(title) if title is not None else (None, None)
            connection.execute(
                "INSERT INTO conversations (id, title, created_at, title_kind,"
                " title_search, title_search_tr) VALUES (?, ?, ?, ?, ?, ?)",
                (conversation.id, title, conversation.created_at, kind, folded, turkish),
            )
        return conversation

    def list_conversations(self, query: str | None) -> list[ConversationSummary]:
        """List or search conversations by last activity, newest first.

        Conversations with no messages are not listed: they are chats the
        owner opened but never sent in, including ones an older client
        created on opening.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            # A chat the owner opened but never sent in has nothing to
            # show, and the apps create one on the first send. A single
            # conversation still reads back whole, so a rename or a message
            # list never 404s on an empty chat.
            rows = summary_rows(connection, query, None)
            return [summary(row) for row in rows if has_messages(row)]

    def get_conversation_summary(self, conversation_id: str) -> ConversationSummary | None:
        """Return one conversation as the list shows it, even with no messages yet."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = summary_rows(connection, None, conversation_id)
        return summary(rows[0]) if rows else None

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
            return summary(summary_rows(connection, None, conversation_id)[0]) if changed else None

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        """Return one conversation, or ``None`` when it does not exist."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "_ConversationRow | None",
                connection.execute(
                    "SELECT id, title, created_at, approval_mode,"
                    " CASE WHEN EXISTS (SELECT 1 FROM runs r"
                    " WHERE r.conversation_id = conversations.id"
                    " AND r.schedule_id IS NOT NULL)"
                    " THEN 'scheduled' ELSE 'chat' END, title_kind"
                    " FROM conversations WHERE id = ?",
                    (conversation_id,),
                ).fetchone(),
            )
        return None if row is None else _row_to_conversation(row)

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
        linked pair by its owner message's row, owner before reply.
        """
        self.initialize()
        with closing(connect(self.database_path)) as db:
            rows = cast(
                "list[_MessageRow]",
                db.execute(
                    "SELECT m.id, m.conversation_id, m.role, m.text, m.created_at, m.run_id,"
                    " r.status, coalesce(r.chat_started, 0), m.rowid, m.items_json,"
                    " m.items_schema FROM messages m"
                    " LEFT JOIN runs r ON r.id = m.run_id"
                    " WHERE m.conversation_id = ? ORDER BY m.created_at, m.id",
                    (conversation_id,),
                ).fetchall(),
            )
        owner_row = {row[5]: row[8] for row in rows if row[2] == "user" and row[5] is not None}

        def placement(row: _MessageRow) -> tuple[int, str, str, int, bool]:
            owner = owner_row.get(row[5]) if row[5] is not None else None
            if owner is None:
                return (0, row[4], row[0], 0, False)
            return (1, "", "", owner, row[2] != "user")

        return [_row_to_message(row) for row in sorted(rows, key=placement)]
