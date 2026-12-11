"""A daily run is tool-free, visible, and not replayed after restart."""

import asyncio
import logging
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import SCHEDULED_RUN_LIMIT_SECONDS, RunLauncher
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.ideas.store import IdeaStore
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import GoalStore


class _Provider:
    count = 0

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        self.count += 1
        assert mcp is None
        yield TextDelta(
            '[{"kind":"chat","title":"One","why":"Useful.","prompt":"One"},'
            '{"kind":"chat","title":"Two","why":"Useful.","prompt":"Two"},'
            '{"kind":"chat","title":"Three","why":"Useful.","prompt":"Three"}]'
        )
        yield Done()


def _ready() -> None:
    raise AssertionError("an ideas run must not check desktop access")


def _generation(settings: Settings, provider: _Provider) -> IdeaGeneration:
    files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    RunStore(settings.database_path).initialize()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
    return IdeaGeneration(
        IdeaStore(settings.data_dir / "ideas.json"),
        files,
        GoalStore(settings.database_path),
        RunLauncher(settings, provider, _ready, None, broker, SCHEDULED_RUN_LIMIT_SECONDS),
        SystemClock(),
    )


def test_daily_uses_one_persisted_slot(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = _Provider()
    generation = _generation(settings, provider)
    now = datetime(2026, 12, 10, 9, tzinfo=UTC)

    async def check() -> None:
        assert generation.start(now, False) is None  # No goals or personal memory yet.
        _ = (tmp_path / "MEMORY.md").write_text("The owner hosts a book club.", encoding="utf-8")
        assert generation.start(now - timedelta(seconds=1), False) is None
        key = generation.start(now, False)
        assert key is not None
        await asyncio.gather(*generation.launcher.tasks)
        run = RunStore(settings.database_path).get_run(key)
        assert run is not None and run.status == "done"
        assert len(generation.store.list_open()) == 3
        assert generation.start(now + timedelta(hours=1), False) is None
        restarted = _generation(settings, provider)
        assert restarted.start(now + timedelta(hours=2), False) is None
        assert provider.count == 1
        assert restarted.start(now + timedelta(days=1), False) is not None
        await asyncio.gather(*restarted.launcher.tasks)
        assert provider.count == 2

    asyncio.run(check())


def test_a_failed_daily_attempt_is_not_retried_every_tick(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = _Provider()
    generation = _generation(settings, provider)
    memory = tmp_path / "MEMORY.md"
    memory.unlink()
    memory.mkdir()  # Every read fails with its path in the message.
    now = datetime(2026, 12, 10, 9, tzinfo=UTC)

    with caplog.at_level(logging.WARNING, logger="maxd.api.idea_generation"):
        for minute in range(39):
            generation.daily(now + timedelta(minutes=minute))

    assert provider.count == 0
    assert generation.store.list_open() == []
    records = [
        record for record in caplog.records if record.getMessage() == "idea_daily_unavailable"
    ]
    assert len(records) == 1
    exc_info = records[0].exc_info
    assert exc_info is not None
    assert str(memory) in str(exc_info[1])
