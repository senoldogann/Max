"""Conversation rows as the chat list reads them: the types and the summary query.

Split from ``store.conversations`` to keep each file small; the store there
reads and writes through these.
"""

import sqlite3
from dataclasses import dataclass
from typing import Literal, cast

from maxd.engine_message_copy import EngineMessageKind, engine_message_kind
from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_text import display_title, message_preview, search_keys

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
    #: Untrusted text (a web page, a search, a desktop view) has entered
    #: this conversation; it never clears (docs/architecture/hands.md).
    tainted: bool


# Per-conversation correlated lookups over the
# messages(conversation_id, created_at, id) index: the window-function
# version ranked every message in the store for every list read, and
# search called a Python function per message. Search runs instr() over
# the folded text every writer stores (migration 15 backfilled older
# rows); an untitled chat has no folded title and matches on messages.
_SUMMARIES = """
SELECT c.id, c.title, c.created_at, c.approval_mode,
       CASE WHEN EXISTS (SELECT 1 FROM runs r
           WHERE r.conversation_id = c.id AND r.schedule_id IS NOT NULL)
           THEN 'scheduled' ELSE 'chat' END,
       c.title_kind,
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
       c.tainted
FROM conversations c
WHERE (:id IS NULL OR c.id = :id)
    AND (:query = ''
         OR instr(c.title_search, :query) > 0
         OR instr(c.title_search_tr, :turkish_query) > 0
         OR EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id
             AND (instr(m.search_text, :query) > 0
                  OR instr(m.search_text_tr, :turkish_query) > 0)))
ORDER BY coalesce(last_at, c.created_at) DESC, c.id DESC
"""


#: One row of the summaries query, in select order.
SummaryRow = tuple[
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
    int,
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


def summary_rows(
    connection: sqlite3.Connection, query: str | None, conversation_id: str | None
) -> list[SummaryRow]:
    folded, turkish = search_keys(query or "")
    return cast(
        "list[SummaryRow]",
        connection.execute(
            _SUMMARIES, {"query": folded, "turkish_query": turkish, "id": conversation_id}
        ).fetchall(),
    )


def has_messages(row: SummaryRow) -> bool:
    """Whether the row's conversation has a message; the count is the eleventh column."""
    count = row[10]
    return count is not None and count > 0


def summary(row: SummaryRow) -> ConversationSummary:
    key, title, created, mode, origin, title_kind, first, last_at, last, role, count, tainted = row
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
        tainted=bool(tainted),
    )
