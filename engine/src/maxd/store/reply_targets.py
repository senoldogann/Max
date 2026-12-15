"""The reply columns of an owner message (task 641): checked, read and compared.

The admission transaction calls these, so a target is checked against the
rows that commit with the message, and a retried ``PUT`` compares the target
it carries with the one stored under the same message id.
"""

import sqlite3
from typing import cast

from maxd.reply_to import ReplyTarget, target_problem
from maxd.rich_items import decode_items


class ReplyTargetInvalid(Exception):
    """The message a reply names is missing, in another chat, or has no such card."""


def check_reply_target(db: sqlite3.Connection, conversation_id: str, target: ReplyTarget) -> None:
    """Raise :class:`ReplyTargetInvalid` unless ``target`` may be replied to here."""
    row = cast(
        "tuple[str, str | None, int | None] | None",
        db.execute(
            "SELECT conversation_id, items_json, items_schema FROM messages WHERE id = ?",
            (target.message_id,),
        ).fetchone(),
    )
    found_in, items = (row[0], decode_items(row[1], row[2])) if row is not None else (None, None)
    problem = target_problem(found_in, items, conversation_id, target)
    if problem is not None:
        raise ReplyTargetInvalid(problem)


def stored_reply_target(db: sqlite3.Connection, message_id: str) -> ReplyTarget | None:
    """The target stored with ``message_id``, or ``None`` for a plain message."""
    row = cast(
        "tuple[str | None, str | None, str | None] | None",
        db.execute(
            "SELECT reply_to_message_id, reply_to_item_id, reply_to_option_id"
            " FROM messages WHERE id = ?",
            (message_id,),
        ).fetchone(),
    )
    if row is None or row[0] is None:
        return None
    return ReplyTarget(row[0], row[1], row[2])


def reply_columns(target: ReplyTarget | None) -> tuple[str | None, str | None, str | None]:
    """The three column values a message row stores for ``target``."""
    if target is None:
        return None, None, None
    return target.message_id, target.item_id, target.option_id
