"""Everything that waits on the owner, in one list (task 334).

The list joins what the store already holds, so no new producer has to run:

* ``approval``: an approval row still ``pending`` (the gate's own rows).
* ``question``: the newest reply of a chat holds an ``ask_owner`` question
  and the owner has not spoken since, so the run waits for an answer.
* ``blocked``: the newest run of a chat ended with a used-up provider
  window (``quota`` or ``reset``) and no message came after it, so the work
  waits for the window to reset.

Dot also lists secret requests. Max has no ``ask_secret`` tool and no
requested-secret table (the vault holds what the owner already saved), so
this list has no such kind; the apps' switches cover the four push kinds,
and only these three produce a row.

The count is the app badge: one number for everything the owner owes an
answer or a wait to.
"""

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from maxd.notify.notifier import BLOCKED_CODES
from maxd.rich_items import QuestionItem, decode_items
from maxd.store.approvals import ApprovalStore
from maxd.store.db import connect, initialize_database
from maxd.store.runs import RunStore

type NeedsYouKind = Literal["approval", "question", "blocked"]

#: How many of each state are read at most: more than a person answers from a list.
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


def _questions(database_path: Path) -> list[NeedsYouItem]:
    """The newest question of each chat that the owner has not answered."""
    with closing(connect(database_path)) as db:
        rows = cast(
            "list[tuple[str, str, str | None, str, str, int | None]]",
            db.execute(
                "SELECT m.id, m.conversation_id, m.run_id, m.created_at,"
                " m.items_json, m.items_schema"
                " FROM messages m"
                " WHERE m.role = 'assistant' AND m.items_json IS NOT NULL"
                " AND NOT EXISTS ("
                "   SELECT 1 FROM messages n"
                "   WHERE n.conversation_id = m.conversation_id AND n.role = 'user'"
                "   AND (n.created_at > m.created_at"
                "        OR (n.created_at = m.created_at AND n.id > m.id)))"
                " ORDER BY m.created_at DESC, m.id DESC LIMIT ?",
                (MOST_ITEMS,),
            ).fetchall(),
        )
    items: list[NeedsYouItem] = []
    answered: set[str] = set()
    for message_id, conversation_id, run_id, created_at, items_json, schema in rows:
        if conversation_id in answered:
            continue
        question = next(
            (
                item.question
                for item in decode_items(items_json, schema) or []
                if isinstance(item, QuestionItem)
            ),
            None,
        )
        if question is None:
            continue
        answered.add(conversation_id)
        items.append(
            NeedsYouItem(
                id=message_id,
                kind="question",
                run_id=run_id or "",
                conversation_id=conversation_id,
                title=_cut(question),
                since=created_at,
            )
        )
    return items


def _later_conversations(db: sqlite3.Connection, chats: Sequence[tuple[str, str]]) -> set[str]:
    """Chats in ``chats`` (id, since) with a user message after ``since``."""
    if not chats:
        return set()
    values = ", ".join("(?, ?)" for _ in chats)
    params = tuple(value for pair in chats for value in pair)
    rows = cast(
        "list[tuple[str]]",
        db.execute(
            f"WITH chats(conversation_id, since) AS (VALUES {values})"
            " SELECT DISTINCT m.conversation_id FROM messages m"
            " JOIN chats c ON m.conversation_id = c.conversation_id"
            " WHERE m.role = 'user' AND m.created_at > c.since",
            params,
        ).fetchall(),
    )
    return {row[0] for row in rows}


def _blocked(database_path: Path) -> list[NeedsYouItem]:
    """The newest run of each chat that stopped on a used-up provider window."""
    with closing(connect(database_path)) as db:
        rows = cast(
            "list[tuple[str, str, str]]",
            db.execute(
                "SELECT id, conversation_id, created_at FROM runs"
                " WHERE status = 'error' ORDER BY created_at DESC, id DESC LIMIT ?",
                (MOST_ITEMS,),
            ).fetchall(),
        )
        newest: dict[str, tuple[str, str]] = {}
        for run_id, conversation_id, created_at in rows:
            newest.setdefault(conversation_id, (run_id, created_at))
        errors = RunStore(database_path).terminal_errors([run_id for run_id, _ in newest.values()])
        blocked: list[tuple[str, str, str, str]] = []
        for conversation_id, (run_id, created_at) in newest.items():
            error = errors.get(run_id)
            if error is not None and error.code in BLOCKED_CODES:
                blocked.append((conversation_id, run_id, created_at, error.message))
        later = _later_conversations(db, [(chat, since) for chat, _, since, _ in blocked])
    items: list[NeedsYouItem] = []
    for conversation_id, run_id, created_at, message in blocked:
        if conversation_id in later:
            continue
        items.append(
            NeedsYouItem(
                id=run_id,
                kind="blocked",
                run_id=run_id,
                conversation_id=conversation_id,
                title=_cut(message),
                since=created_at,
            )
        )
    return items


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
