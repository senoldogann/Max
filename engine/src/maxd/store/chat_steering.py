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
from maxd.store.db import connect
from maxd.store.run_wake import notify_run_changed

# A queued skill run in the same chat at or before ``r``: it must run as its
# own turn with its approved instructions, and later messages wait behind it.
_SKILL_RUN_AT_OR_BEFORE = (
    "SELECT 1 FROM skill_invocations i JOIN runs q ON q.id = i.run_id"
    " WHERE q.conversation_id = r.conversation_id AND q.status = 'queued'"
    " AND q.rowid <= r.rowid"
)
# A queued owner turn in the same chat at or before ``r`` whose message
# carries a file: steering delivers text only, so that turn must run as
# its own turn for the file to reach the provider, and later messages
# wait behind it (task 723).
_FILE_TURN_AT_OR_BEFORE = (
    "SELECT 1 FROM runs q JOIN messages fm ON fm.run_id = q.id AND fm.role = 'user'"
    " JOIN attachments a ON a.message_id = fm.id"
    " WHERE q.conversation_id = r.conversation_id AND q.status = 'queued'"
    " AND q.schedule_id IS NULL AND q.rowid <= r.rowid"
)


@dataclass(frozen=True, slots=True)
class SteeredMessage:
    """One queued owner message a running run took in, its run's and chat's ids."""

    run_id: str
    text: str
    message_id: str
    conversation_id: str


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
    message after it start as their own turns, in order. The same holds
    for the first queued turn whose message carries a file (task 723):
    the note could carry only its text, so steering it would mark the
    turn done without the file ever reaching the run.
    """
    now = datetime.now(UTC).isoformat()
    data = event_to_dict(Done())
    claimed: list[tuple[str, str, str, str]] = []  # run id, owner text, created_at, message id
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
            "list[tuple[str, str, str, str]]",
            db.execute(
                "SELECT r.id, m.text, r.created_at, m.id FROM runs r"
                " JOIN messages m ON m.run_id = r.id AND m.role = 'user'"
                " WHERE r.conversation_id = ? AND r.status = 'queued'"
                " AND r.schedule_id IS NULL AND r.id <> ?"
                f" AND NOT EXISTS ({_SKILL_RUN_AT_OR_BEFORE})"
                f" AND NOT EXISTS ({_FILE_TURN_AT_OR_BEFORE})"
                " ORDER BY r.rowid, m.rowid",
                (running[0], run_id),
            ).fetchall(),
        )
        seen: set[str] = set()
        for steered_id, text, created_at, message_id in rows:
            claimed.append((steered_id, text, created_at, message_id))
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
    return [
        SteeredMessage(run_id=item[0], text=item[1], message_id=item[3], conversation_id=running[0])
        for item in claimed
    ]
