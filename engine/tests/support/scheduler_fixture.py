"""The shared fixture behind the scheduler tests.

A fake clock drives the scheduler loop by hand and a recording provider
stands in for the model, so nothing here waits on real time or a network.
"""

import asyncio
from collections.abc import AsyncIterator, Collection
from contextlib import closing
from datetime import UTC, datetime
from typing import cast

from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.goals import ScheduleStore
from support.turns import owner_turns
from support.waits import HANG_GUARD_SECONDS


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


class FakeClock:
    def __init__(self, value: str) -> None:
        self.value = parse_time(value)
        self.delays: asyncio.Queue[float] = asyncio.Queue()
        self.tick: asyncio.Queue[None] = asyncio.Queue()

    def now(self) -> datetime:
        return self.value

    async def sleep(self, seconds: float) -> None:
        await self.delays.put(seconds)
        await self.tick.get()

    async def advance(self, value: str) -> None:
        self.value = parse_time(value)
        await self.tick.put(None)

    async def slept(self) -> float:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            return await self.delays.get()


class RecordingProvider:
    def __init__(self) -> None:
        self.messages: list[list[ChatMessage]] = []
        self.raw_messages: list[list[ChatMessage]] = []
        self.choices: list[ModelChoice] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.raw_messages.append(messages)
        self.messages.append(owner_turns(messages))
        self.choices.append(choice)
        yield TextDelta("done")
        yield Done()


def seed_schedule(settings: Settings, spec: ScheduleSpec) -> str:
    row = ScheduleStore(settings.database_path).create(
        spec, datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    )
    with closing(connect(settings.database_path)) as db, db:
        db.execute("UPDATE schedules SET created_at=? WHERE id=?", ("2026-12-10T08:00:00Z", row.id))
    return row.id


async def wait_done(settings: Settings, run_id: str) -> None:
    """A run persists its deltas and outcome on worker threads (task 183),
    so completion is observed by polling, not assumed synchronous."""
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return
            await asyncio.sleep(0.01)


async def wait_runs_ended(tasks: Collection[asyncio.Task[None]]) -> None:
    """Wait until every run in flight has ended, its done callback included.

    A run's ``done`` row is written inside its task, but the launcher frees
    the run's scheduled place in the task's done callback, which runs later.
    A slot due before that waits in the queue behind its own schedule's run
    (one run per schedule), so a test that fires the same schedule again
    waits here first: on the end of the task, never on real time.
    Pass ``app.state.run_tasks``.
    """
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        # gather resolves after the launcher's done callback has run: a
        # task calls its callbacks in the order they were added, and the
        # launcher added its own when it created the task.
        await asyncio.gather(*tasks)


def run_ids(settings: Settings) -> list[str]:
    with closing(connect(settings.database_path)) as db:
        return [cast(str, row[0]) for row in db.execute("SELECT id FROM runs ORDER BY rowid")]
