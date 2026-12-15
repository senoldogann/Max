"""Owner steering: queued owner messages taken into the running reply."""

import json
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.diagnostics.current import write_run_end
from maxd.providers.base import Done
from maxd.providers.events import event_to_dict
from maxd.reply_to import ReplyTarget, prompt_quote, resolve_reply
from maxd.rich_items import decode_items
from maxd.store.db import connect
from maxd.store.run_wake import notify_run_changed

# A queued skill run in the same chat at or before ``r``: it must run as its
# own turn with its approved instructions, and later messages wait behind it.
_SKILL_RUN_AT_OR_BEFORE = (
    "SELECT 1 FROM skill_invocations i JOIN runs q ON q.id = i.run_id"
    " WHERE q.conversation_id = r.conversation_id AND q.status = 'queued'"
    " AND q.rowid <= r.rowid"
)


@dataclass(frozen=True, slots=True)
class SteeredMessage:
    """One queued owner message a running run took in, and its run's id."""

    run_id: str
    text: str


def claim_steered_messages(path: Path, run_id: str) -> list[SteeredMessage]:
    """Take every queued owner message in ``run_id``'s chat into that run.

    The steering claim (task 340), made at a tool boundary of the running
    run: one ``BEGIN IMMEDIATE`` transaction, so parallel tool calls race
    and exactly one result carries the notes, and a stop or finish that
    lands first leaves nothing to claim. Only an interactive chat run
    steers: still ``running``, no schedule. Each claimed run ends
    ``done`` with ``chat_started`` set and a terminal ``Done`` event, so
    its watchers see started then done, and ``steered_into`` names the
    run that received it; the owner message row itself is untouched.
    When nothing qualifies the list is empty and the queued runs start
    next, as they did before steering. A queued skill run (task 236) is
    never steered: the claim stops before the first one, so it and every
    message after it start as their own turns, in order.
    """
    now = datetime.now(UTC).isoformat()
    data = event_to_dict(Done())
    claimed: list[tuple[str, str, str]] = []  # run id, owner text, created_at
    with closing(connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        running = cast(
            "tuple[str] | None",
            db.execute(
                "SELECT conversation_id FROM runs WHERE id = ?"
                " AND status = 'running' AND schedule_id IS NULL",
                (run_id,),
            ).fetchone(),
        )
        if running is None:
            return []
        rows = cast(
            "list[tuple[str, str, str, str | None, str | None, str | None, str | None]]",
            db.execute(
                "SELECT r.id, m.text, r.created_at, m.reply_to_message_id,"
                " m.reply_to_item_id, m.reply_to_option_id, m.reply_to_card_url FROM runs r"
                " JOIN messages m ON m.run_id = r.id AND m.role = 'user'"
                " WHERE r.conversation_id = ? AND r.status = 'queued'"
                " AND r.schedule_id IS NULL AND r.id <> ?"
                f" AND NOT EXISTS ({_SKILL_RUN_AT_OR_BEFORE})"
                " ORDER BY r.rowid, m.rowid",
                (running[0], run_id),
            ).fetchall(),
        )
        seen: set[str] = set()
        for steered_id, text, created_at, reply_id, item_id, option_id, card_url in rows:
            if reply_id is not None:
                # A steered reply keeps its quote (task 275): the running
                # run sees the referent, fenced as data.
                target = ReplyTarget(reply_id, item_id, option_id, card_url)
                original = db.execute(
                    "SELECT role, text, items_json, items_schema FROM messages WHERE id = ?",
                    (reply_id,),
                ).fetchone()
                resolved = resolve_reply(
                    target,
                    author=original[0] if original else None,
                    text=original[1] if original else None,
                    items=decode_items(original[2], original[3]) if original else None,
                )
                quote = prompt_quote(target, resolved, original[1] if original else None)
                text = f"{quote}\n\n{text}" if text else quote
            claimed.append((steered_id, text, created_at))
            if steered_id in seen:
                continue
            seen.add(steered_id)
            db.execute(
                "UPDATE runs SET status = 'done', chat_started = 1, finished_at = ?,"
                " steered_into = ? WHERE id = ? AND status = 'queued'",
                (now, run_id, steered_id),
            )
            db.execute(
                "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, ?, ?, ?)",
                (steered_id, data["type"], json.dumps(data), now),
            )
    for steered_id in dict.fromkeys(item[0] for item in claimed):
        created_at = next(item[2] for item in claimed if item[0] == steered_id)
        # The one run-end line every terminal run gets, before the notify.
        write_run_end(steered_id, Done(), created_at, now)
        notify_run_changed(path, steered_id)
    return [SteeredMessage(run_id=item[0], text=item[1]) for item in claimed]
