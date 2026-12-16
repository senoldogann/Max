"""A run's reply and terminal event, written inside the transaction that ends it.

Every path that ends a run (the chat queue, scheduled and private runs, a
stop, the watchdog, restart recovery) writes through here, so the rule that
a run's drawn pictures arrive with its reply lives in one place (task 331).
"""

import json
import sqlite3
import uuid
from dataclasses import dataclass

from maxd.json_types import JsonObject
from maxd.store.conversation_text import search_keys
from maxd.store.drawn_images import claim_drawn, drew_unclaimed


@dataclass(frozen=True, slots=True)
class ReplyItems:
    """What a reply carries besides its text: typed items and the tool digest."""

    items_json: str | None = None
    items_schema: int | None = None
    tool_digest: str | None = None


def insert_reply(
    db: sqlite3.Connection,
    run_id: str,
    conversation_id: str | None,
    reply: str,
    now: str,
    items: ReplyItems | None = None,
) -> str | None:
    """Write the run's assistant message and give it every picture the run drew.

    A run that drew pictures gets a message even when its text is empty (it
    answered with the picture alone, failed, or was stopped), so the owner
    always sees what it drew and the sweep never takes a picture its run
    reported as attached (review-526-r1). Returns the message id, or
    ``None`` when there was nothing to write.
    """
    if conversation_id is None:
        # A memory reflection run has no conversation to reply in.
        return None
    if not reply and not drew_unclaimed(db, run_id):
        return None
    carried = items or ReplyItems()
    folded, turkish = search_keys(reply)
    message_id = uuid.uuid4().hex
    db.execute(
        "INSERT INTO messages (id, conversation_id, role, text, created_at, run_id,"
        " search_text, search_text_tr, items_json, items_schema, tool_digest)"
        " VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            message_id,
            conversation_id,
            reply,
            now,
            run_id,
            folded,
            turkish,
            carried.items_json,
            carried.items_schema,
            carried.tool_digest,
        ),
    )
    claim_drawn(db, run_id, message_id)
    return message_id


def insert_terminal_event(db: sqlite3.Connection, run_id: str, data: JsonObject, now: str) -> None:
    """Persist the run's terminal event."""
    db.execute(
        "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
        (run_id, data["type"], json.dumps(data), now),
    )
