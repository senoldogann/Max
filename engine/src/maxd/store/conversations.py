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
from maxd.store.conversation_text import display_title, message_preview, search_keys
from maxd.store.db import connect, initialize_database
from maxd.store.device_proof import DeviceProof, DeviceProofError, verify_and_consume_proof


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex


#: What a conversation is, stored at creation (migration 21): the owner
#: started it (``chat``), a schedule owns it (``schedule``), or an engine
#: job (ideas, memory tidy) runs in it (``engine``). It never changes with
#: the runs inside: a scheduled run in an owner chat leaves it a chat.
#: Engine chats stay out of the chat list; each engine job kind reuses
#: one. The apps open the newest ``chat`` conversation on a cold connect,
#: so a schedule or engine chat never becomes the main chat.
ConversationKind = Literal["chat", "schedule", "engine"]
#: The origin the API reports, mapped from the kind with no shape change:
#: a schedule chat is ``scheduled``; a chat and an engine chat are ``chat``,
#: as engine chats read before the kind was stored.
ConversationOrigin = Literal["chat", "scheduled"]
EngineTitleKind = Literal["ideas", "memory_tidy"]
ConversationTitleKind = Literal["literal", "ideas", "memory_tidy"]


@dataclass(frozen=True, slots=True)
class Conversation:
    """A conversation row, with its stored kind."""

    id: str
    title: str | None
    created_at: str
    approval_mode: ApprovalMode
    kind: ConversationKind
    title_kind: ConversationTitleKind

    @property
    def origin(self) -> ConversationOrigin:
        """The API origin mapped from the kind; see ``ConversationOrigin``."""
        return "scheduled" if self.kind == "schedule" else "chat"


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
    #: The typed items stored with the reply, as JSON, and the envelope
    #: version they were written with. Both null on every plain text message.
    items_json: str | None = None
    items_schema: int | None = None


type _ConversationRow = tuple[
    str, str | None, str, ApprovalMode, ConversationKind, ConversationTitleKind
]


def _row_to_conversation(row: _ConversationRow) -> Conversation:
    return Conversation(*row)


type _MessageRow = tuple[
    str, str, str, str, str, str | None, str | None, int, int, str | None, int | None
]


def _row_to_message(row: _MessageRow) -> Message:
    return Message(*row[:6], row[6], bool(row[7]), row[9], row[10])


# Per-conversation correlated lookups over the
# messages(conversation_id, created_at, id) index: the window-function
# version ranked every message in the store for every list read, and
# search called a Python function per message. Search runs instr() over
# the folded text every writer stores (migration 15 backfilled older
# rows); an untitled chat has no folded title and matches on messages.
_SUMMARIES = """
SELECT c.id, c.title, c.created_at, c.approval_mode, c.kind, c.title_kind,
       (SELECT m.text FROM messages m
           WHERE m.conversation_id = c.id AND m.role = 'user'
           ORDER BY m.created_at, m.id LIMIT 1),
       (SELECT m.created_at FROM messages m
           WHERE m.conversation_id = c.id
           ORDER BY m.created_at DESC, m.id DESC LIMIT 1) AS last_at,
       (SELECT m.text FROM messages m
           WHERE m.conversation_id = c.id
           ORDER BY m.created_at DESC, m.id DESC LIMIT 1),
       (SELECT m.role FROM messages m
           WHERE m.conversation_id = c.id
           ORDER BY m.created_at DESC, m.id DESC LIMIT 1),
       (SELECT count(*) FROM messages m WHERE m.conversation_id = c.id)
FROM conversations c
WHERE (:id IS NOT NULL OR c.kind != 'engine')
    AND (:id IS NULL OR c.id = :id)
    AND (:query = ''
         OR instr(c.title_search, :query) > 0
         OR instr(c.title_search_tr, :turkish_query) > 0
         OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id
             AND (instr(m.search_text, :query) > 0
                  OR instr(m.search_text_tr, :turkish_query) > 0)))
ORDER BY coalesce(last_at, c.created_at) DESC, c.id DESC
"""


#: One row of the summaries query, in select order.
_SummaryRow = tuple[
    str,
    str | None,
    str,
    ApprovalMode,
    ConversationKind,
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


def _stored_title(title: str | None, kind: ConversationKind) -> str | None:
    """Drop the engine's own fallback title from a schedule conversation.

    A schedule conversation the scheduler named ``LEGACY_SCHEDULED_TITLE``
    reads as unnamed, so the list shows the schedule's prompt; a title the
    owner set stays as it is.
    """
    if kind == "schedule" and title == LEGACY_SCHEDULED_TITLE:
        return None
    return title


def _summary_rows(
    connection: sqlite3.Connection, query: str | None, conversation_id: str | None
) -> list[_SummaryRow]:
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
    key, title, created, mode, kind, title_kind, first, last_at, last, role, count = row
    stored = _stored_title(title, kind)
    return ConversationSummary(
        id=key,
        title=stored,
        created_at=created,
        approval_mode=mode,
        kind=kind,
        title_kind=title_kind,
        display_title=display_title(stored, first),
        last_message_at=last_at,
        preview=message_preview(last),
        preview_kind=engine_message_kind(title_kind, count or 0, role, last),
    )


def _insert_conversation(connection: sqlite3.Connection, conversation: Conversation) -> None:
    """Insert one conversation row, with its folded title for search."""
    title = conversation.title
    folded, turkish = search_keys(title) if title is not None else (None, None)
    connection.execute(
        "INSERT INTO conversations (id, title, created_at, kind, title_kind,"
        " title_search, title_search_tr) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            conversation.id,
            title,
            conversation.created_at,
            conversation.kind,
            conversation.title_kind,
            folded,
            turkish,
        ),
    )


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
            _insert_conversation(connection, conversation)
        return conversation

    def engine_conversation(self, title: str, title_kind: EngineTitleKind) -> Conversation:
        """The one engine conversation for a job kind, created on first use.

        Each engine job kind reuses its conversation instead of opening a
        new chat per pass; the job's prompt never carries the earlier
        passes' history, so reuse changes nothing the model sees. The
        select and the insert share one immediate transaction, so two
        passes starting together still get one conversation. The oldest
        matching row wins when a store from before migration 21 holds
        several; the rest stay readable by id, out of the chat list.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = cast(
                "_ConversationRow | None",
                connection.execute(
                    "SELECT id, title, created_at, approval_mode, kind, title_kind"
                    " FROM conversations WHERE kind = 'engine' AND title_kind = ?"
                    " ORDER BY created_at, id LIMIT 1",
                    (title_kind,),
                ).fetchone(),
            )
            if row is not None:
                return _row_to_conversation(row)
            conversation = Conversation(
                id=_new_id(),
                title=title,
                created_at=_utc_now(),
                approval_mode="full_auto",
                kind="engine",
                title_kind=title_kind,
            )
            _insert_conversation(connection, conversation)
            return conversation

    def list_conversations(self, query: str | None) -> list[ConversationSummary]:
        """List or search conversations by last activity, newest first.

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
                _summary(_summary_rows(connection, None, conversation_id)[0]) if changed else None
            )

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        """Return one conversation, or ``None`` when it does not exist."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            row = cast(
                "_ConversationRow | None",
                connection.execute(
                    "SELECT id, title, created_at, approval_mode, kind, title_kind"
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
