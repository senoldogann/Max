"""Shared helpers for the run lifecycle tests (task 142)."""

import asyncio
from datetime import UTC, datetime
from typing import cast

from maxd.api.run_limits import RunLimits
from maxd.settings import Settings
from maxd.store import Run, RunStore, connect
from support.waits import HANG_GUARD_SECONDS

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
DUE = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)


def terminal_events(settings: Settings, run_id: str) -> list[dict[str, object]]:
    events = RunStore(settings.database_path).list_events(run_id, 0)
    return [
        cast(dict[str, object], event.data) for event in events if event.type in ("done", "error")
    ]


async def wait_finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


def only_run_id(settings: Settings) -> str:
    with connect(settings.database_path) as db:
        rows = db.execute("SELECT id FROM runs ORDER BY rowid").fetchall()
    assert len(rows) == 1
    return cast(str, rows[0][0])


def desktop_ready() -> None:
    return None


def limits(chat: float, scheduled: float) -> RunLimits:
    return RunLimits(
        chat_seconds=chat,
        scheduled_seconds=scheduled,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
        advance_retry_seconds=(0.0, 0.0, 0.0),
    )
