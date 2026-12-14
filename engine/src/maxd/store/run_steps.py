"""Owner-facing run snapshots over existing storage, not a second event log."""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from maxd.activity import ActivityState
from maxd.store.db import connect, initialize_database

type RunStepKind = Literal[
    "web_search",
    "browser_navigation",
    "browser_action",
    "mac_action",
    "memory_search",
    "memory_edit",
    "approval_requested",
    "approval_resolved",
]

# These provider events record requests, not tool execution or success. No
# argument, result, summary or opaque provider call id belongs in this read.
_TOOL_KINDS: dict[str, RunStepKind] = {
    "web_search": "web_search",
    "browser_navigate": "browser_navigation",
    "browser_act": "browser_action",
    "browser_upload": "browser_action",
    "web_fetch": "browser_navigation",
    "desktop_act": "mac_action",
    "memory_recall": "memory_search",
    "memory_write": "memory_edit",
    "memory_append": "memory_edit",
}
_APPROVAL_KINDS: dict[str, RunStepKind] = {
    "approval_requested": "approval_requested",
    "approval_resolved": "approval_resolved",
}
_STEP_LIMIT = 200
_STATE_QUERY = """
SELECT CASE
    WHEN r.status = 'done' THEN 'finished'
    WHEN r.status = 'error' THEN CASE WHEN EXISTS (
        SELECT 1 FROM run_events e
        WHERE e.run_id = r.id AND e.type = 'error'
        AND CASE WHEN json_valid(e.data) THEN json_extract(e.data, '$.code') END = 'interrupted'
    ) THEN 'interrupted' ELSE 'failed' END
    WHEN EXISTS (
        SELECT 1 FROM approvals a WHERE a.run_id = r.id AND a.status = 'pending'
    ) THEN 'waiting'
    ELSE 'running'
END
FROM runs r WHERE r.id = ?
"""


@dataclass(frozen=True, slots=True)
class RunStep:
    """One stable timeline row; only a kind, timestamp, and storage event id."""

    id: int
    kind: RunStepKind
    time: str


@dataclass(frozen=True, slots=True)
class RunSteps:
    """The run's state and up to 200 most recent recognized steps, oldest first."""

    state: ActivityState
    steps: list[RunStep]
    truncated: bool


def read_run_steps(database_path: Path, run_id: str) -> RunSteps | None:
    """Read one consistent run snapshot with two indexed reads and a bounded result."""
    initialize_database(database_path)
    names = ", ".join("?" for _ in _TOOL_KINDS)
    with closing(connect(database_path)) as db:
        # Both reads see the same point in time, even while a run finishes.
        db.execute("BEGIN")
        state = cast("tuple[ActivityState] | None", db.execute(_STATE_QUERY, (run_id,)).fetchone())
        if state is None:
            return None
        rows = cast(
            "list[tuple[int, str, str, str | None]]",
            db.execute(
                "SELECT id, type, created_at, CASE WHEN type = 'tool_call' AND json_valid(data)"
                " THEN json_extract(data, '$.name') END AS tool_name"
                " FROM run_events WHERE run_id = ?"
                " AND (type IN ('approval_requested', 'approval_resolved')"
                f" OR tool_name IN ({names}))"
                " ORDER BY id DESC LIMIT ?",
                (run_id, *_TOOL_KINDS, _STEP_LIMIT + 1),
            ).fetchall(),
        )
    steps = [
        RunStep(event_id, _APPROVAL_KINDS[event_type] if name is None else _TOOL_KINDS[name], time)
        for event_id, event_type, time, name in reversed(rows[:_STEP_LIMIT])
    ]
    return RunSteps(state[0], steps, truncated=len(rows) > _STEP_LIMIT)
