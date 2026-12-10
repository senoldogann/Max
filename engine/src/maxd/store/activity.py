"""Read the rows the activity feed derives from.

Only the newest finished runs, plus scheduled runs waiting on an approval,
are loaded, with just the events, first user messages and schedule prompts
those runs need, so the feed stays a cheap read over the existing tables
instead of a parallel log.
"""

import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from maxd.activity import ActivityItem, activity_items
from maxd.json_types import JsonObject
from maxd.schedules.models import ApprovalMode
from maxd.store.conversations import EngineTitleKind
from maxd.store.db import connect, initialize_database
from maxd.store.runs import Run, RunEvent

_RUN_COLUMNS = (
    "id, conversation_id, status, created_at, finished_at, approval_mode, provider, schedule_id"
)

type _RunRow = tuple[str, str, str, str, str | None, ApprovalMode, str | None, str | None]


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
    )


def _placeholders(values: Sequence[str]) -> str:
    return ", ".join("?" for _ in values)


@dataclass(frozen=True, slots=True)
class ActivityStore:
    """The activity read model over the runs tables."""

    database_path: Path

    def list_items(self, limit: int) -> list[ActivityItem]:
        """The newest ``limit`` activity items, newest first.

        A scheduled run that is waiting for an approval is an item too, so
        the owner sees why it has not finished.
        """
        initialize_database(self.database_path)
        with closing(connect(self.database_path)) as connection:
            run_rows = cast(
                "list[_RunRow]",
                connection.execute(
                    f"SELECT {_RUN_COLUMNS} FROM runs"
                    " WHERE status IN ('done', 'error')"
                    " OR (status = 'running' AND schedule_id IS NOT NULL"
                    " AND EXISTS (SELECT 1 FROM approvals a"
                    " WHERE a.run_id = runs.id AND a.status = 'pending'))"
                    " ORDER BY COALESCE(finished_at, created_at) DESC, created_at DESC, id DESC"
                    " LIMIT ?",
                    (limit,),
                ).fetchall(),
            )
            runs = [_row_to_run(row) for row in run_rows]
            if not runs:
                return []
            run_ids = [run.id for run in runs]
            events = _events(connection, run_ids)
            conversation_ids = sorted({run.conversation_id for run in runs})
            title_kinds = _engine_title_kinds(connection, conversation_ids)
            message_rows = cast(
                "list[tuple[str, str]]",
                connection.execute(
                    "SELECT conversation_id, text FROM messages WHERE role = 'user'"
                    f" AND conversation_id IN ({_placeholders(conversation_ids)})"
                    " ORDER BY rowid ASC",
                    conversation_ids,
                ).fetchall(),
            )
            schedule_ids = sorted({run.schedule_id for run in runs if run.schedule_id is not None})
            schedule_rows: list[tuple[str, str]] = []
            if schedule_ids:
                schedule_rows = cast(
                    "list[tuple[str, str]]",
                    connection.execute(
                        "SELECT id, prompt FROM schedules"
                        f" WHERE id IN ({_placeholders(schedule_ids)})",
                        schedule_ids,
                    ).fetchall(),
                )
        first_user_messages: dict[str, str] = {}
        for conversation_id, text in message_rows:
            first_user_messages.setdefault(conversation_id, text)
        rows = activity_items(runs, events, first_user_messages, dict(schedule_rows))
        return [
            replace(row, engine_title_kind=title_kinds.get(row.conversation_id)) for row in rows
        ]


def _events(connection: sqlite3.Connection, run_ids: list[str]) -> list[RunEvent]:
    rows = cast(
        "list[tuple[int, str, str, str, str]]",
        connection.execute(
            "SELECT id, run_id, type, data, created_at FROM run_events"
            f" WHERE run_id IN ({_placeholders(run_ids)})"
            " AND type IN ('tool_call', 'error', 'approval_requested', 'approval_resolved')"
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
