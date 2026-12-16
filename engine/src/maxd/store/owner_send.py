"""An owner send inside the admission transaction: replay check and message row.

Split out of ``chat_queue.py`` with the reply target (task 641), so both files
stay under the 400-line rule; ``chat_queue`` re-exports the public names.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from typing import cast
from uuid import uuid4

from maxd.agent.instant.admission import MessageSource
from maxd.reply_to import ReplyTarget
from maxd.store.attachments import claimed_ids
from maxd.store.conversation_text import search_keys
from maxd.store.reply_targets import reply_columns, stored_reply_target
from maxd.store.skills import invocation_pin
from maxd.turn_location import TurnLocation


def _location_json(location: TurnLocation | None) -> str | None:
    """The stored location: rounded first, so a precise fix never lands."""
    return location.rounded().model_dump_json() if location is not None else None


class MessageIDConflict(Exception):
    """An existing message ID was reused for different content or a different chat."""


@dataclass(frozen=True, slots=True)
class SkillInvocation:
    skill_id: str
    revision: int

    def digest(self, owner_text: str) -> str:
        data = json.dumps([self.skill_id, self.revision, owner_text], ensure_ascii=True)
        return hashlib.sha256(data.encode("ascii")).hexdigest()


def _same_queue_request(
    db: sqlite3.Connection,
    row: tuple[str, str, str, str | None],
    conversation_id: str,
    text: str,
    skill: SkillInvocation | None,
) -> str:
    if row[0] != conversation_id or row[2] != "user" or row[3] is None:
        raise MessageIDConflict
    run_id = row[3]
    pin = invocation_pin(db, run_id)
    if skill is None:
        matches = pin is None and row[1] == text
    else:
        matches = pin is not None and pin.request_digest == skill.digest(text)
    if not matches:
        raise MessageIDConflict
    return run_id


@dataclass(frozen=True, slots=True)
class OwnerSend:
    """One owner send as the admission transaction compares and stores it."""

    conversation_id: str
    text: str
    message_id: str | None
    attachment_ids: tuple[str, ...]
    skill: SkillInvocation | None
    reply_to: ReplyTarget | None
    location: TurnLocation | None
    source: MessageSource | None = None


def replayed_run(db: sqlite3.Connection, send: OwnerSend) -> str | None:
    """The run a stored message with this id made, or ``None`` for a new id.

    The same id must carry the same text, files in the same order (task 760),
    reply target (task 641), location (task 460) and source (task 691); anything else is a
    :class:`MessageIDConflict`.
    """
    if send.message_id is None:
        return None
    row = cast(
        "tuple[str, str, str, str | None, str | None, str | None] | None",
        db.execute(
            "SELECT conversation_id, text, role, run_id, source, location_json"
            " FROM messages WHERE id = ?",
            (send.message_id,),
        ).fetchone(),
    )
    if row is None:
        return None
    if row[5] != _location_json(send.location):
        raise MessageIDConflict
    existing = _same_queue_request(db, row[:4], send.conversation_id, send.text, send.skill)
    if claimed_ids(db, send.message_id) != send.attachment_ids:
        raise MessageIDConflict
    if stored_reply_target(db, send.message_id) != send.reply_to or row[4] != send.source:
        raise MessageIDConflict
    return existing


def insert_owner_message(
    db: sqlite3.Connection, send: OwnerSend, text: str, stamp: str, run_id: str
) -> str:
    stored_message_id = send.message_id or uuid4().hex
    folded, turkish = search_keys(text)
    db.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
        " search_text, search_text_tr, reply_to_message_id, reply_to_item_id,"
        " reply_to_option_id, source, location_json)"
        " VALUES (?, ?, 'user', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            stored_message_id,
            send.conversation_id,
            text,
            stamp,
            run_id,
            folded,
            turkish,
            *reply_columns(send.reply_to),
            send.source,
            _location_json(send.location),
            send.source,
        ),
    )
    return stored_message_id
