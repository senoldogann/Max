"""Conversation and message rows: their shapes and the list query.

Split out of ``conversations.py`` (the store) so both files stay under
the 400-line rule; the public names are re-exported from
``maxd.store.conversations``.
"""

import sqlite3
from dataclasses import dataclass
from typing import Literal, cast

from maxd.engine_message_copy import EngineMessageKind, engine_message_kind
from maxd.reply_to import ReplyTarget
from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_text import display_title, message_preview, search_keys

#: What a conversation is, stored at creation (migration 23): the owner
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
    #: Untrusted text (a web page, a search, a desktop view) has entered
    #: this conversation; it never clears (docs/architecture/hands.md).
    tainted: bool
    pinned: bool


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
    #: The short record of the tool calls the run that wrote this reply
    #: made and what they returned (task 338). Null on owner messages and
    #: on replies whose run called no tool. History building reads it;
    #: the apps never see it.
    tool_digest: str | None = None
    #: ``scheduled_event`` on a scheduled run's user turn (migration
    #: 23), null on every owner or engine message.
    kind: str | None = None
    #: The running run this owner message steered (task 340), when it did.
    steered_into: str | None = None
    #: What this owner message replies to (task 641), when it is a reply.
    reply_to: ReplyTarget | None = None
    #: ``idea`` on an accepted idea's prompt (task 641), null otherwise.
    origin: str | None = None
    #: The phone's approximate location on this turn as JSON (task 460),
    #: rounded before storage; null on a message sent without one.
    location_json: str | None = None


type ConversationRow = tuple[
    str, str | None, str, ApprovalMode, ConversationKind, ConversationTitleKind
]


def row_to_conversation(row: ConversationRow) -> Conversation:
    return Conversation(*row)


type MessageRow = tuple[
    str,
    str,
    str,
    str,
    str,
    str | None,
    str | None,
    int,
    int,
    str | None,
    int | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
]


def row_to_message(row: MessageRow) -> Message:
    reply_to = ReplyTarget(row[14], row[15], row[16]) if row[14] is not None else None
    return Message(
        *row[:6],
        row[6],
        bool(row[7]),
        row[9],
        row[10],
        row[11],
        row[12],
        row[13],
        reply_to,
        row[17],
        row[18],
    )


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
       (SELECT count(*) FROM messages m WHERE m.conversation_id = c.id),
       c.tainted, c.pinned
FROM conversations c
WHERE (:id IS NOT NULL OR c.kind != 'engine')
    AND (:id IS NULL OR c.id = :id)
    AND (:query = ''
         OR instr(c.title_search, :query) > 0
         OR instr(c.title_search_tr, :turkish_query) > 0
         OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id
             AND (instr(m.search_text, :query) > 0
                  OR instr(m.search_text_tr, :turkish_query) > 0)))
ORDER BY c.pinned DESC, coalesce(last_at, c.created_at) DESC, c.id DESC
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
    int,
    int,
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


def summary_rows(
    connection: sqlite3.Connection, query: str | None, conversation_id: str | None
) -> list[_SummaryRow]:
    folded, turkish = search_keys(query or "")
    return cast(
        "list[_SummaryRow]",
        connection.execute(
            _SUMMARIES, {"query": folded, "turkish_query": turkish, "id": conversation_id}
        ).fetchall(),
    )


def has_messages(row: _SummaryRow) -> bool:
    """Whether the row's conversation has a message; the count is the eleventh column."""
    count = row[10]
    return count is not None and count > 0


def summary_from_row(row: _SummaryRow) -> ConversationSummary:
    (
        key,
        title,
        created,
        mode,
        kind,
        title_kind,
        first,
        last_at,
        last,
        role,
        count,
        tainted,
        pinned,
    ) = row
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
        tainted=bool(tainted),
        pinned=bool(pinned),
    )


def insert_conversation(connection: sqlite3.Connection, conversation: Conversation) -> None:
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
