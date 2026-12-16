"""Durable scheduled Resume work awaiting an in-process admission (task 771)."""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from maxd.store.db import connect


@dataclass(frozen=True, slots=True)
class QueuedManualResume:
    run_id: str
    conversation_id: str
    schedule_id: str

    @property
    def queue_key(self) -> str:
        return f"manual_resume:{self.run_id}"


type ScheduledQueueRows = tuple[list[QueuedManualResume], list[tuple[str, str]]]


def scheduled_queue_rows(path: Path) -> ScheduledQueueRows:
    """Parked manual resumes and the older slots already reserved on acceptance."""
    with closing(connect(path)) as db:
        rows = cast(
            "list[tuple[str, str, str, int]]",
            db.execute(
                "SELECT r.id, r.conversation_id, r.schedule_id, rr.kind IS 'manual' FROM runs r"
                " LEFT JOIN run_resumes rr ON rr.new_run_id = r.id"
                " WHERE r.status = 'queued' AND r.schedule_id IS NOT NULL"
                " AND r.conversation_id IS NOT NULL ORDER BY r.rowid"
            ).fetchall(),
        )
    return (
        [QueuedManualResume(run, chat, schedule) for run, chat, schedule, manual in rows if manual],
        [(run, schedule) for run, _chat, schedule, manual in rows if not manual],
    )
