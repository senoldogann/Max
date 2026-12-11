"""Conversations and their messages."""

import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from maxd.engine_message_copy import EngineMessageKind, engine_message_kind
from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_text import display_title, message_preview, search_keys, search_matches
from maxd.store.db import connect, initialize_database
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex


#: Where a conversation came from: the owner started it (``chat``), or a
#: scheduled slot created it (``scheduled``). Derived, never stored: a
#: conversation is scheduled exactly when one of its runs carries a
#: ``schedule_id``. The apps open the newest ``chat`` conversation on a cold
#: connect, so a scheduled run never becomes the main chat.
ConversationOrigin = Literal["chat", "scheduled"]
EngineTitleKind = Literal["ideas", "memory_tidy"]
ConversationTitleKind = Literal["literal", "ideas", "memory_tidy"]


@dataclass(frozen=True, slots=True)
class Conversation:
    """A conversation row, with its derived origin."""

    id: str
    title: str | None
    created_at: str
    approval_mode: ApprovalMode
    origin: ConversationOrigin
    title_kind: ConversationTitleKind


@dataclass(frozen=True, slots=True)
class ConversationSummary(Conversation):
    """The conversation row plus the fields needed by the chat list."""

    display_title: str | None
    last_message_at: str | None
    preview: str | None
    preview_kind: EngineMessageKind | None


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


type _ConversationRow = tuple[
    str, str | None, str, ApprovalMode, ConversationOrigin, ConversationTitleKind
]


def _row_to_conversation(row: _ConversationRow) -> Conversation:
    return Conversation(*row)


type _MessageRow = tuple[str, str, str, str, str, str | None, str | None, int]


def _row_to_message(row: _MessageRow) -> Message:
    return Message(*row[:-1], bool(row[-1]))


# Rank message ids, not text, so the sorts do not copy all message bodies.
_SUMMARIES = """
WITH ranked AS (
    SELECT id, conversation_id, role,
           row_number() OVER (
               PARTITION BY conversation_id ORDER BY created_at DESC, id DESC
           ) AS latest,
           count(*) OVER (PARTITION BY conversation_id) AS message_count,
           row_number() OVER (
               PARTITION BY conversation_id ORDER BY role != 'user', created_at, id
           ) AS first_user
    FROM messages
    WHERE :id IS NULL OR conversation_id = :id
),
-- One pass over runs for the whole list; a per-row EXISTS rescans runs for
-- every conversation, because runs has no conversation_id index.
scheduled AS (
    SELECT DISTINCT conversation_id FROM runs
    WHERE schedule_id IS NOT NULL AND (:id IS NULL OR conversation_id = :id)
)
SELECT c.id, c.title, c.created_at, c.approval_mode,
       CASE WHEN s.conversation_id IS NOT NULL THEN 'scheduled' ELSE 'chat' END,
       c.title_kind, first.text, last.created_at, last.text, newest.role, newest.message_count
FROM conversations c
LEFT JOIN scheduled s ON s.conversation_id = c.id
LEFT JOIN ranked oldest ON oldest.conversation_id = c.id
    AND oldest.first_user = 1 AND oldest.role = 'user'
LEFT JOIN ranked newest ON newest.conversation_id = c.id AND newest.latest = 1
LEFT JOIN messages first ON first.id = oldest.id
LEFT JOIN messages last ON last.id = newest.id
WHERE (:id IS NULL OR c.id = :id)
    AND (:query = '' OR search_matches(coalesce(c.title, ''), :query, :turkish_query)
         OR c.id IN (
             SELECT conversation_id FROM messages WHERE search_matches(text, :query, :turkish_query)
         ))
ORDER BY coalesce(last.created_at, c.created_at) DESC, c.id DESC
"""


#: One row of the summaries query, in select order.
_SummaryRow = tuple[
    str,
    str | None,
    str,
    ApprovalMode,
    ConversationOrigin,
    ConversationTitleKind,
    str | None,
    str | None,
    str | None,
    str | None,
    int | None,
]


#: The title the scheduler used to store on a scheduled conversation.
#: Older rows still carry it; the list reads it as no title, so the
#: schedule's prompt shows instead, or the apps' localized fallback.
LEGACY_SCHEDULED_TITLE = "Scheduled work"


def _stored_title(title: str | None, origin: ConversationOrigin) -> str | None:
    """Drop the engine's own fallback title from a scheduled conversation.

    A scheduled conversation the scheduler named ``LEGACY_SCHEDULED_TITLE``
    reads as unnamed, so the list shows the schedule's prompt; a title the
    owner set stays as it is.
    """
    if origin == "scheduled" and title == LEGACY_SCHEDULED_TITLE:
        return None
    return title


def _summary_rows(
    connection: sqlite3.Connection, query: str | None, conversation_id: str | None
) -> list[_SummaryRow]:
    connection.create_function("search_matches", 3, search_matches, deterministic=True)
    folded, turkish = search_keys(query or "")
    return cast(
        "list[_SummaryRow]",
        connection.execute(
            _SUMMARIES, {"query": folded, "turkish_query": turkish, "id": conversation_id}
        ).fetchall(),
    )


def _has_messages(row: _SummaryRow) -> bool:
    """Whether the row's conversation has a message; the count is the last column."""
    count = row[10]
    return count is not None and count > 0


def _summary(row: _SummaryRow) -> ConversationSummary:
    key, title, created, mode, origin, title_kind, first, last_at, last, role, count = row
    stored = _stored_title(title, origin)
    return ConversationSummary(
        id=key,
        title=stored,
        created_at=created,
        approval_mode=mode,
        origin=origin,
        title_kind=title_kind,
        display_title=display_title(stored, first),
        last_message_at=last_at,
        preview=message_preview(last),
        preview_kind=engine_message_kind(title_kind, count or 0, role, last),
    )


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
            connection.execute(
                "INSERT INTO conversations (id, title, created_at, title_kind) VALUES (?, ?, ?, ?)",
                (conversation.id, conversation.title, conversation.created_at, kind),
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
            rows = _summary_rows(connection, query, None)
            return [_summary(row) for row in rows if _has_messages(row)]

    def get_conversation_summary(self, conversation_id: str) -> ConversationSummary | None:
        """Return one conversation as the list shows it, even with no messages yet."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            rows = _summary_rows(connection, None, conversation_id)
        return _summary(rows[0]) if rows else None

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
            changed = connection.execute(
                "UPDATE conversations SET title = coalesce(?, title),"
                " title_kind = CASE WHEN ? IS NULL THEN title_kind ELSE 'literal' END,"
                " approval_mode = coalesce(?, approval_mode) WHERE id = ?",
                (title, title, approval_mode, conversation_id),
            ).rowcount
            return (
                _summary(_summary_rows(connection, None, conversation_id)[0]) if changed else None
            )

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

    def add_message(self, conversation_id: str, role: str, text: str) -> Message:
        """Append a message to a conversation and return it."""
        self.initialize()
        message = Message(
            id=_new_id(),
            conversation_id=conversation_id,
            role=role,
            text=text,
            created_at=_utc_now(),
        )
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO messages (id, conversation_id, role, text, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    message.id,
                    message.conversation_id,
                    message.role,
                    message.text,
                    message.created_at,
                ),
            )
        return message

    def list_messages(self, conversation_id: str) -> list[Message]:
        """Place each linked reply directly after its owner message."""
        self.initialize()
        with closing(connect(self.database_path)) as db:
            rows = cast(
                "list[_MessageRow]",
                db.execute(
                    "SELECT m.id, m.conversation_id, m.role, m.text, m.created_at, m.run_id,"
                    " r.status, coalesce(r.chat_started, 0) FROM messages m"
                    " LEFT JOIN runs r ON r.id = m.run_id"
                    " LEFT JOIN messages u ON u.run_id = m.run_id"
                    " AND u.role = 'user' AND u.conversation_id = m.conversation_id"
                    " WHERE m.conversation_id = ?"
                    " ORDER BY u.id IS NOT NULL,"
                    " CASE WHEN u.id IS NULL THEN m.created_at END,"
                    " CASE WHEN u.id IS NULL THEN m.id END,"
                    " u.rowid, m.role != 'user'",
                    (conversation_id,),
                ).fetchall(),
            )
        return [_row_to_message(row) for row in rows]
