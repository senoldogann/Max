"""Read the rows the activity feed derives from.

Only the newest runs are loaded, with just the events, the message that
started each run and schedule prompts those runs need, so the feed stays a
cheap read over the existing tables instead of a parallel log. Two reads
exist because ``running`` rows are an API 3 addition: an app that has not
asked for them gets the finished runs and scheduled runs waiting on an
approval, exactly as before, since it fails to decode a state it does not
know.
"""

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from maxd.activity import ActivityItem, activity_items
from maxd.engine_message_copy import activity_outcome_kind
from maxd.json_types import JsonObject
from maxd.schedules.models import ApprovalMode
from maxd.store.conversations import EngineTitleKind
from maxd.store.db import connect, initialize_database
from maxd.store.run_resume import resumable_context_ids
from maxd.store.runs import Run, RunEvent, RunKind

_RUN_COLUMNS = (
    "id, conversation_id, status, created_at, finished_at, approval_mode, provider, schedule_id, "
    "steered_into, activity_title, activity_outcome, activity_narrative, kind"
)

#: Background memory passes have no Activity row; keyed on kind,
#: never on a NULL conversation.
_NOT_BACKGROUND = "kind NOT IN ('memory_reflection', 'memory_review')"

type _RunRow = tuple[
    str,
    str,
    str,
    str,
    str | None,
    ApprovalMode,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    str | None,
    RunKind,
]


def _row_to_run(row: _RunRow) -> Run:
    return Run(
        id=row[0],
        conversation_id=row[1],
        status=row[2],
        created_at=row[3],
        finished_at=row[4],
        approval_mode=row[5],
        provider=row[6],
        schedule_id=row[7],
        steered_into=row[8],
        activity_title=row[9],
        activity_outcome=row[10],
        activity_narrative=row[11],
        kind=row[12],
    )


def _placeholders(values: Sequence[str]) -> str:
    return ", ".join("?" for _ in values)


@dataclass(frozen=True, slots=True)
class ActivityStore:
    """The activity read model over the runs tables."""

    database_path: Path
    #: False under a provider that cannot resume a cut-off run (task 333).
    resume_supported: bool = True

    def list_items(self, limit: int) -> list[ActivityItem]:
        """The newest ``limit`` finished or waiting rows, newest first.

        A scheduled run that is waiting for an approval is an item too, so
        the owner sees why it has not finished. No row is ``running``, so
        an app that predates that state still decodes the feed.
        """
        rows = self._derive(_FINISHED_OR_WAITING, limit)
        return [row for row in rows if row.state != "running"]

    def list_items_with_running(self, limit: int) -> list[ActivityItem]:
        """The newest ``limit`` rows, newest first, including every run still
        queued or running, so in-progress work is visible."""
        return self._derive(_ALL_RUNS, limit)

    def _derive(self, runs_query: str, limit: int) -> list[ActivityItem]:
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            runs = _runs(connection, runs_query, limit)
            if not runs:
                return []
            run_ids = [run.id for run in runs]
            conversation_ids = sorted(
                {run.conversation_id for run in runs if run.conversation_id is not None}
            )
            events = _events(connection, run_ids)
            title_kinds = _engine_title_kinds(connection, conversation_ids)
            run_prompts = _run_prompts(connection, run_ids)
            conversation_titles = _conversation_titles(connection, conversation_ids)
            main_chat_id = _main_chat_id(connection)
            schedule_prompts = _schedule_prompts(connection, runs)
        rows = activity_items(
            runs,
            events,
            run_prompts,
            schedule_prompts,
            conversation_titles,
            main_chat_id,
            frozenset(resumable_context_ids(self.database_path, run_ids))
            if self.resume_supported
            else frozenset(),
        )
        return [
            replace(
                row,
                engine_title_kind=(title_kind := title_kinds.get(row.conversation_id)),
                outcome_kind=activity_outcome_kind(title_kind, row.outcome),
            )
            for row in rows
        ]


_ORDER = " ORDER BY COALESCE(finished_at, created_at) DESC, created_at DESC, id DESC LIMIT ?"

#: Finished runs, plus scheduled runs waiting on an approval.
_FINISHED_OR_WAITING = (
    f"SELECT {_RUN_COLUMNS} FROM runs"
    f" WHERE {_NOT_BACKGROUND} AND steered_into IS NULL"
    " AND (status IN ('done', 'error')"
    " OR (status = 'running' AND schedule_id IS NOT NULL"
    " AND EXISTS (SELECT 1 FROM approvals a"
    " WHERE a.run_id = runs.id AND a.status = 'pending')))" + _ORDER
)

#: Every run, in flight or finished.
_ALL_RUNS = (
    f"SELECT {_RUN_COLUMNS} FROM runs WHERE {_NOT_BACKGROUND}"
    " AND steered_into IS NULL"
    " AND status IN ('queued', 'running', 'done', 'error')" + _ORDER
)


def _runs(connection: sqlite3.Connection, query: str, limit: int) -> list[Run]:
    rows = cast("list[_RunRow]", connection.execute(query, (limit,)).fetchall())
    return [_row_to_run(row) for row in rows]


def _run_prompts(connection: sqlite3.Connection, run_ids: list[str]) -> dict[str, str]:
    # The message that started each run, immutable per run (task 773):
    # the user message linked to the run by run_id wins, so editing a
    # schedule or an owner message sharing its stamp never renames a
    # running or past run. A legacy scheduled run (version 22) stored its
    # prompt unlinked in its own schedule conversation at the run's exact
    # creation stamp, matched as the Feed matches it; an older chat run
    # with no link still takes the newest owner message at or before it.
    # A scheduled run with no own message names no prompt here, so the
    # live schedule prompt is only the last fallback.
    rows = cast(
        "list[tuple[str, str | None]]",
        connection.execute(
            "SELECT r.id, COALESCE("
            " (SELECT m.text FROM messages m WHERE m.run_id = r.id AND m.role = 'user'"
            "  ORDER BY m.rowid LIMIT 1),"
            " CASE WHEN c.kind = 'schedule' THEN"
            "  (SELECT m.text FROM messages m WHERE m.conversation_id = r.conversation_id"
            "   AND m.role = 'user' AND m.run_id IS NULL AND m.kind IS NULL"
            "   AND m.created_at = r.created_at ORDER BY m.rowid LIMIT 1)"
            " END,"
            " CASE WHEN c.kind != 'schedule' THEN"
            "  (SELECT m.text FROM messages m WHERE m.conversation_id = r.conversation_id"
            "   AND m.role = 'user' AND m.created_at <= r.created_at"
            "   ORDER BY m.created_at DESC, m.rowid DESC LIMIT 1)"
            " END)"
            " FROM runs r LEFT JOIN conversations c ON c.id = r.conversation_id"
            f" WHERE r.id IN ({_placeholders(run_ids)})",
            run_ids,
        ).fetchall(),
    )
    return {run_id: text for run_id, text in rows if text is not None}


def _conversation_titles(
    connection: sqlite3.Connection, conversation_ids: list[str]
) -> dict[str, str | None]:
    rows = cast(
        "list[tuple[str, str | None]]",
        connection.execute(
            "SELECT id, title FROM conversations WHERE title_kind = 'literal'"
            f" AND id IN ({_placeholders(conversation_ids)})",
            conversation_ids,
        ).fetchall(),
    )
    return dict(rows)


def _schedule_prompts(connection: sqlite3.Connection, runs: list[Run]) -> dict[str, str]:
    schedule_ids = sorted({run.schedule_id for run in runs if run.schedule_id is not None})
    if not schedule_ids:
        return {}
    rows = cast(
        "list[tuple[str, str]]",
        connection.execute(
            f"SELECT id, prompt FROM schedules WHERE id IN ({_placeholders(schedule_ids)})",
            schedule_ids,
        ).fetchall(),
    )
    return dict(rows)


def _events(connection: sqlite3.Connection, run_ids: list[str]) -> list[RunEvent]:
    rows = cast(
        "list[tuple[int, str, str, str, str]]",
        connection.execute(
            "SELECT id, run_id, type, data, created_at FROM run_events"
            f" WHERE run_id IN ({_placeholders(run_ids)})"
            " AND type IN ('tool_call', 'error', 'approval_requested', 'approval_resolved',"
            " 'step_refused')"
            " ORDER BY id ASC",
            run_ids,
        ).fetchall(),
    )
    return [
        RunEvent(
            id=row[0],
            run_id=row[1],
            type=row[2],
            data=cast(JsonObject, json.loads(row[3])),
            created_at=row[4],
        )
        for row in rows
    ]


def _engine_title_kinds(
    connection: sqlite3.Connection, conversation_ids: list[str]
) -> dict[str, EngineTitleKind]:
    rows = cast(
        "list[tuple[str, EngineTitleKind]]",
        connection.execute(
            "SELECT id, title_kind FROM conversations WHERE title_kind IN ('ideas', 'memory_tidy')"
            f" AND id IN ({_placeholders(conversation_ids)})",
            conversation_ids,
        ).fetchall(),
    )
    return dict(rows)


def _main_chat_id(connection: sqlite3.Connection) -> str | None:
    """The owner's main chat: the chat conversation with the newest
    activity, the same pick the apps make on a cold connect. A schedule
    or engine conversation is never the main chat."""
    row = cast(
        "tuple[str] | None",
        connection.execute(
            "SELECT c.id FROM conversations c WHERE c.kind = 'chat'"
            " ORDER BY coalesce("
            "(SELECT max(m.created_at) FROM messages m WHERE m.conversation_id = c.id),"
            " c.created_at) DESC, c.id DESC LIMIT 1"
        ).fetchone(),
    )
    return None if row is None else row[0]
