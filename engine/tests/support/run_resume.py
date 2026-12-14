"""Shared fixtures for the resume and scheduled-retry tests (task 333)."""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime

from maxd.api.run_launch import RunLauncher
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from support.waits import HANG_GUARD_SECONDS

NOW = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
DUE = datetime(2026, 12, 13, 9, 5, tzinfo=UTC)


class TurnProvider:
    """Replays scripted turns, capturing what each call received."""

    def __init__(self, turns: list[list[StreamEvent] | None]) -> None:
        self.turns = turns
        self.calls: list[tuple[list[ChatMessage], str]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.calls.append((list(messages), system_prompt))
        turn = self.turns.pop(0) if self.turns else [TextDelta("extra"), Done()]
        if turn is None:  # hang until the run is cancelled
            await asyncio.Event().wait()
            return
        for event in turn:
            yield event


def wait_for(predicate: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.01)


def headers(token: str) -> dict[str, str]:
    return {"X-Max-API": "3", "Authorization": f"Bearer {token}"}


def limits(retry_seconds: float) -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
        advance_retry_seconds=(0.0, 0.0, 0.0),
        scheduled_retry_seconds=retry_seconds,
    )


def launcher_for(settings: Settings, provider: TurnProvider, retry_seconds: float) -> RunLauncher:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    return RunLauncher(
        settings,
        provider,
        lambda: None,
        None,
        broker,
        limits(retry_seconds),
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


def runs_of(settings: Settings) -> list[tuple[str, str, str | None]]:
    with connect(settings.database_path) as db:
        rows = db.execute("SELECT id, status, schedule_id FROM runs ORDER BY rowid").fetchall()
    return [(row[0], row[1], row[2]) for row in rows]


async def wait_idle(launcher: RunLauncher) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while launcher.tasks:
            await asyncio.sleep(0.01)


def scheduled_cut_off(
    settings: Settings, provider: TurnProvider, first_turn: list[StreamEvent]
) -> RunLauncher:
    provider.turns.insert(0, first_turn)
    launcher = launcher_for(settings, provider, retry_seconds=0.01)
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Check the inbox", kind="once", run_at=DUE), NOW
    )
    launcher.scheduled(DueSlot(schedule, DUE))
    return launcher
