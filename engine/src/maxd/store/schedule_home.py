"""A schedule's home chat in the store: create it, or find it again.

Every schedule runs in one home chat (task 566): the owner chat a
one-off was created in, or a dedicated ``schedule`` chat created with
the schedule. ``schedules.conversation_id`` points at it and is
``ON DELETE SET NULL``, so deleting the home leaves the schedule
homeless and the next run creates a fresh dedicated chat here.
Callers hold ``BEGIN IMMEDIATE``; every function here writes inside
the caller's transaction.
"""

import sqlite3
from typing import cast
from uuid import uuid4

from maxd.schedules.home import dedicated_home_title, home_chat_id
from maxd.schedules.models import ApprovalMode, ScheduleKind, ScheduleOut
from maxd.store.conversation_text import search_keys


def create_dedicated_home(
    db: sqlite3.Connection, prompt: str, approval_mode: ApprovalMode, stamp: str
) -> str:
    """Insert the dedicated ``schedule`` chat a schedule runs in; return its id.

    The title is the prompt's short line (schedules have no name), and
    the chat carries the schedule's approval mode, so a follow-up the
    owner types there keeps that mode.
    """
    conversation_id = uuid4().hex
    title = dedicated_home_title(prompt)
    folded, turkish = search_keys(title)
    db.execute(
        "INSERT INTO conversations (id, title, created_at, approval_mode, kind,"
        " title_search, title_search_tr) VALUES (?, ?, ?, ?, 'schedule', ?, ?)",
        (conversation_id, title, stamp, approval_mode, folded, turkish),
    )
    return conversation_id


def home_for_new_schedule(
    db: sqlite3.Connection,
    kind: ScheduleKind,
    prompt: str,
    approval_mode: ApprovalMode,
    calling_chat_id: str | None,
    stamp: str,
) -> str:
    """Resolve a new schedule's home inside its create transaction.

    The calling chat's kind is read here, under the write lock, so a
    chat deleted or never an owner chat (an engine job's) cannot
    become a home; the rule itself is ``schedules.home.home_chat_id``.
    """
    calling_kind: str | None = None
    if calling_chat_id is not None:
        row = cast(
            "tuple[str] | None",
            db.execute(
                "SELECT kind FROM conversations WHERE id = ?", (calling_chat_id,)
            ).fetchone(),
        )
        calling_kind = row[0] if row is not None else None
    existing = home_chat_id(kind, calling_chat_id, calling_kind)
    if existing is not None:
        return existing
    return create_dedicated_home(db, prompt, approval_mode, stamp)


def resolve_home(db: sqlite3.Connection, schedule: ScheduleOut, stamp: str) -> str:
    """The chat this schedule's next run appends to, inside the claim.

    The stored home when it still exists; when the pointer is NULL
    (the home was deleted, or the schedule predates home chats and
    was never backfilled) a fresh dedicated chat is created and
    stored on the schedule in the same transaction.
    """
    if schedule.conversation_id is not None:
        row = db.execute(
            "SELECT 1 FROM conversations WHERE id = ?", (schedule.conversation_id,)
        ).fetchone()
        if row is not None:
            return schedule.conversation_id
    conversation_id = create_dedicated_home(db, schedule.prompt, schedule.approval_mode, stamp)
    db.execute(
        "UPDATE schedules SET conversation_id = ? WHERE id = ?",
        (conversation_id, schedule.id),
    )
    return conversation_id
