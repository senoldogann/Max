"""Everything that waits on the owner, in one list (task 334).

The list joins what the store already holds, so no new producer has to run:

* ``approval``: an approval row still ``pending`` (the gate's own rows).
* ``question``: the newest reply of a chat holds an ``ask_owner`` question
  and the owner has not spoken since, so the run waits for an answer.
* ``blocked``: the newest finished run of a chat ended with a used-up
  provider window (``quota`` or ``reset``) and no message came after it, so
  the work waits for the window to reset; a later run that finished
  successfully ends the wait.

Dot also lists secret requests. Max has no ``ask_secret`` tool and no
requested-secret table (the vault holds what the owner already saved), so
this list has no such kind; the apps' switches cover the four push kinds,
and only these three produce a row.

The count is the app badge: one number for everything the owner owes an
answer or a wait to.
"""

from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from maxd.notify.notifier import BLOCKED_CODES
from maxd.rich_items import ITEMS_SCHEMA, QuestionItem, decode_items
from maxd.store.approvals import ApprovalStore
from maxd.store.db import connect, initialize_database
from maxd.store.runs import RunStore

type NeedsYouKind = Literal["approval", "question", "blocked"]

#: How many of each state are read at most: more than a person answers from a list.
#: Each read filters and deduplicates in SQL before it applies this limit (task 739).
MOST_ITEMS = 200
#: How long a title is, as the activity rows cut it.
TITLE_CHARS = 120


@dataclass(frozen=True, slots=True)
class NeedsYouItem:
    """One thing that waits.

    ``id`` is the approval's id for a card and the message's or the run's id
    otherwise; ``since`` is the ISO 8601 UTC time it started waiting; ``title``
    is the owner-facing text the row shows under the kind's own sentence.
    """

    id: str
    kind: NeedsYouKind
    run_id: str
    conversation_id: str
    title: str
    since: str


@dataclass(frozen=True, slots=True)
class NeedsYou:
    """Everything that waits, oldest first, and how many things that is."""

    count: int
    items: tuple[NeedsYouItem, ...]


def _cut(text: str, limit: int = TITLE_CHARS) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1].rstrip() + "…"


def _approvals(database_path: Path) -> list[NeedsYouItem]:
    return [
        NeedsYouItem(
            id=approval.id,
            kind="approval",
            run_id=approval.run_id,
            conversation_id=approval.conversation_id or "",
            title=_cut(approval.summary),
            since=approval.created_at,
        )
        for approval in ApprovalStore(database_path).list(["pending"], MOST_ITEMS)
    ]


#: The newest unanswered question of each chat, filtered and deduplicated
#: before the limit, so newer cards or answered questions never push it out.
_QUESTIONS_SQL = """
SELECT id, conversation_id, run_id, created_at, items_json, items_schema FROM (
  SELECT m.id, m.conversation_id, m.run_id, m.created_at, m.items_json, m.items_schema,
    ROW_NUMBER() OVER (
      PARTITION BY m.conversation_id ORDER BY m.created_at DESC, m.id DESC) AS newest
  FROM messages m
  WHERE m.role = 'assistant' AND m.items_schema = ?
  AND EXISTS (
    SELECT 1 FROM json_each(CASE WHEN json_valid(m.items_json) THEN m.items_json ELSE '[]' END) j
    WHERE (CASE WHEN j.type = 'object' THEN json_extract(j.value, '$.type') END) = 'question')
  AND NOT EXISTS (
    SELECT 1 FROM messages n
    WHERE n.conversation_id = m.conversation_id AND n.role = 'user'
    AND n.kind IS NULL
    AND (n.created_at > m.created_at OR (n.created_at = m.created_at AND n.id > m.id))))
WHERE newest = 1 ORDER BY created_at DESC, id DESC LIMIT ?
"""

#: The newest finished run of each chat when it stopped on a used-up window
#: and no owner message came after it, filtered before the limit. Finished
#: means done or error: a later successful edit or ask-again ends the wait
#: even though it writes no new owner message (task 778).
_BLOCKED_SQL = f"""
SELECT id, conversation_id, created_at FROM (
  SELECT r.id, r.conversation_id, r.created_at, r.status,
    ROW_NUMBER() OVER (
      PARTITION BY r.conversation_id ORDER BY r.created_at DESC, r.id DESC) AS newest
  FROM runs r WHERE r.status IN ('done', 'error')) AS latest
WHERE newest = 1
AND status = 'error'
AND (
  SELECT json_extract(e.data, '$.code') FROM run_events e
  WHERE e.run_id = latest.id AND e.type = 'error' ORDER BY e.id DESC LIMIT 1
) IN ({", ".join("?" for _ in BLOCKED_CODES)})
AND NOT EXISTS (
  SELECT 1 FROM messages n
  WHERE n.conversation_id = latest.conversation_id AND n.role = 'user'
  AND n.created_at > latest.created_at)
ORDER BY created_at DESC, id DESC LIMIT ?
"""


def _question_text(items_json: str, schema: int | None) -> str | None:
    return next(
        (
            item.question
            for item in decode_items(items_json, schema) or []
            if isinstance(item, QuestionItem)
        ),
        None,
    )


def _questions(database_path: Path) -> list[NeedsYouItem]:
    """The newest question of each chat that the owner has not answered."""
    with closing(connect(database_path)) as db:
        rows = cast(
            "list[tuple[str, str, str | None, str, str, int | None]]",
            db.execute(_QUESTIONS_SQL, (ITEMS_SCHEMA, MOST_ITEMS)).fetchall(),
        )
    return [
        NeedsYouItem(
            id=message_id,
            kind="question",
            run_id=run_id or "",
            conversation_id=conversation_id,
            title=_cut(question),
            since=created_at,
        )
        for message_id, conversation_id, run_id, created_at, items_json, schema in rows
        if (question := _question_text(items_json, schema)) is not None
    ]


def _blocked(database_path: Path) -> list[NeedsYouItem]:
    """The newest finished run of each chat that stopped on a used-up window."""
    with closing(connect(database_path)) as db:
        rows = cast(
            "list[tuple[str, str, str]]",
            db.execute(_BLOCKED_SQL, (*BLOCKED_CODES, MOST_ITEMS)).fetchall(),
        )
    errors = RunStore(database_path).terminal_errors([run_id for run_id, _, _ in rows])
    return [
        NeedsYouItem(
            id=run_id,
            kind="blocked",
            run_id=run_id,
            conversation_id=conversation_id,
            title=_cut(error.message),
            since=created_at,
        )
        for run_id, conversation_id, created_at in rows
        if (error := errors.get(run_id)) is not None and error.code in BLOCKED_CODES
    ]


def read_needs_you(database_path: Path) -> NeedsYou:
    """Everything that waits at this moment, oldest first.

    Oldest first means the row that has waited longest is at the top: the one
    the owner should answer first.
    """
    initialize_database(database_path)
    items: Sequence[NeedsYouItem] = [
        *_approvals(database_path),
        *_questions(database_path),
        *_blocked(database_path),
    ]
    ordered = tuple(sorted(items, key=lambda item: (item.since, item.kind, item.id)))
    return NeedsYou(count=len(ordered), items=ordered)


def needs_you_count(database_path: Path) -> int:
    """The number the app badge shows: the length of :func:`read_needs_you`."""
    return read_needs_you(database_path).count
