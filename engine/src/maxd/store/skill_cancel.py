"""Atomic retirement outcomes for accepted but unstarted skill runs."""

import json
import sqlite3
from typing import cast


def cancel_waiting_skill_runs(db: sqlite3.Connection, skill_id: str, stamp: str) -> list[str]:
    rows = cast(
        "list[tuple[str]]",
        db.execute(
            "UPDATE runs SET status = 'error', finished_at = ?"
            " WHERE id IN (SELECT run_id FROM skill_invocations WHERE skill_id = ?)"
            " AND status = 'queued' AND chat_started = 0 RETURNING id",
            (stamp, skill_id),
        ).fetchall(),
    )
    outcome = json.dumps(
        {
            "type": "error",
            "code": "interrupted",
            "message": "This skill was removed before the run started.",
        }
    )
    db.executemany(
        "INSERT INTO run_events (run_id, type, data, created_at) VALUES (?, 'error', ?, ?)",
        [(run_id, outcome, stamp) for (run_id,) in rows],
    )
    return [run_id for (run_id,) in rows]
