"""Memory tidy and text-job runs at shutdown and under a stop.

Task 411 (audit N-B1-1 and N-B1-3): once close() has begun, a tidy run or
a text job starts nothing and leaves no run row; and a stop landing while
a text job commits its private result keeps that result and the run's
outcome together. Real SQLite, gates on events, no sleeps.
"""

import asyncio
import errno
import json
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.agent.run_tokens import RunTokens
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import EngineClosing, RunLauncher, RunToolAccess
from maxd.api.text_job import TextJob
from maxd.ideas.store import IdeaStore
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import MemoryConsolidation
from maxd.memory.files import MEMORY_BUDGET_BYTES
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import connect
from maxd.store.goals import GoalStore
from maxd.store.policy import PolicyStore
from support.run_stop import (
    HeldProvider,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
    wait_cancelling,
)
from support.waits import HANG_GUARD_SECONDS


def _row_count(settings: Settings, table: str) -> int:
    with connect(settings.database_path) as db:
        row = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    return int(row[0])


def _job(commit: "BlockingCommit") -> TextJob:
    return TextJob("Ideas", "ideas", "You suggest ideas.", "the data", commit.commit)


class BlockingCommit:
    """A text job's commit that waits for ``release`` and records what it saved."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.saved: list[str] = []

    def commit(self, text: str) -> str:
        self.entered.set()
        assert self.release.wait(HANG_GUARD_SECONDS)
        self.saved.append(text)
        return "saved"


def test_close_refuses_tidy_and_text_jobs(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        access = RunToolAccess(
            "http://127.0.0.1:9/memory", RunTokens(), False, PolicyStore(settings.database_path)
        )
        commit = BlockingCommit()
        commit.release.set()
        conversations = _row_count(settings, "conversations")
        await launcher.close()
        with pytest.raises(EngineClosing):
            _ = launcher.text_job(_job(commit))
        with pytest.raises(EngineClosing):
            _ = launcher.consolidate(access, "snapshot")
        assert _row_count(settings, "runs") == 0
        assert _row_count(settings, "conversations") == conversations
        assert not launcher.tasks
        assert provider.prompts == []

    asyncio.run(scenario())


class _Records(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def test_callers_treat_a_closing_engine_as_not_started(tmp_path: Path) -> None:
    """The ideas refresh sees EngineClosing (its route answers 503); the
    daily check and the memory tidy log one quiet line and start nothing."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        # Over the budget, so the tidy is due as soon as memory changes.
        memory = "The owner likes tea.\n" * (MEMORY_BUDGET_BYTES // 20 + 1)
        _ = (tmp_path / "MEMORY.md").write_text(memory, encoding="utf-8")
        ideas = IdeaGeneration(
            IdeaStore(settings.data_dir / "ideas.json"),
            files,
            GoalStore(settings.database_path),
            launcher,
            SystemClock(),
            lambda: "Europe/Istanbul",
            lambda: "en-US",
        )
        consolidation = MemoryConsolidation(
            settings.data_dir, files, PolicyStore(settings.database_path), timedelta(hours=1)
        )
        access = RunToolAccess(
            "http://127.0.0.1:9/memory", RunTokens(), False, PolicyStore(settings.database_path)
        )
        consolidation.start_with(lambda snapshot: launcher.consolidate(access, snapshot), None)
        records = _Records()
        root = logging.getLogger("maxd")
        root.addHandler(records)
        try:
            await launcher.close()
            with pytest.raises(EngineClosing):
                _ = await ideas.refresh(datetime(2026, 12, 12, 10, 0, tzinfo=UTC))
            await ideas.daily(datetime(2026, 12, 12, 10, 0, tzinfo=UTC))
            consolidation.changed(len(memory.encode()))
            assert _row_count(settings, "runs") == 0
            assert provider.prompts == []
            assert [r.getMessage() for r in records.records if r.levelno >= logging.WARNING] == []
        finally:
            root.removeHandler(records)

    asyncio.run(scenario())


def test_a_stop_during_a_text_job_commit_keeps_outcome_and_ideas_together(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        commit = BlockingCommit()
        try:
            run_id = launcher.text_job(_job(commit))
            assert run_id is not None
            assert await asyncio.to_thread(commit.entered.wait, HANG_GUARD_SECONDS)
            run_task = next(iter(launcher.tasks))
            stop_all = asyncio.create_task(launcher.stop_all())
            await wait_cancelling(run_task)
            commit.release.set()
            stopped = await asyncio.wait_for(stop_all, HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)

            events = run_events(settings, run_id)
            terminals = [event for event in events if event[0] in ("done", "error")]
            assert len(terminals) == 1
            # Both saved, or neither: here the commit had begun, so both.
            assert (commit.saved, terminals[0], stopped) == (
                ["reply to the data"],
                ("done", None),
                [],
            )
        finally:
            commit.release.set()
            await launcher.close()

    asyncio.run(scenario())


def test_a_text_job_whose_commit_cannot_write_ends_with_that_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    def full_disk(_text: str) -> str:
        raise OSError(errno.ENOSPC, "No space left on device")

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        job = TextJob("Ideas", "ideas", "You suggest ideas.", "the data", full_disk)
        try:
            run_id = launcher.text_job(job)
            assert run_id is not None
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            events = run_events(settings, run_id)
            # The provider answered and maxd kept running: neither
            # "provider failed" nor "interrupted" would be true.
            assert [event for event in events if event[0] in ("done", "error")] == [
                ("error", "transient")
            ]
        finally:
            await launcher.close()

    with caplog.at_level(logging.ERROR, logger="maxd.api"):
        asyncio.run(scenario())
    messages = [record.getMessage() for record in caplog.records]
    assert messages.count("text_job_commit_failed") == 1
    assert "run_task_failed" not in messages


def _reserved_day(settings: Settings) -> str | None:
    """The day the ideas file records as attempted, read from the file itself."""
    path = settings.data_dir / "ideas.json"
    if not path.exists():
        return None
    stored: dict[str, str | None] = json.loads(path.read_text(encoding="utf-8"))
    return stored["last_attempt"]


def test_a_daily_ideas_check_refused_by_a_closing_engine_keeps_its_day(tmp_path: Path) -> None:
    """Task 436: a settings restart closes admission while the scheduler still
    ticks. A daily check refused in that window gives its day back, so the
    engine that starts next still makes today's ideas."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        _ = (tmp_path / "MEMORY.md").write_text("The owner likes tea.\n", encoding="utf-8")
        now = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)

        def ideas_on(launcher: RunLauncher) -> IdeaGeneration:
            return IdeaGeneration(
                IdeaStore(settings.data_dir / "ideas.json"),
                files,
                GoalStore(settings.database_path),
                launcher,
                SystemClock(),
                lambda: "Europe/Istanbul",
                lambda: "en-US",
            )

        restarting = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            restarting.begin_closing()
            await ideas_on(restarting).daily(now)
            assert _reserved_day(settings) is None
            assert _row_count(settings, "runs") == 0
        finally:
            await restarting.close()

        restarted = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            after = ideas_on(restarted)
            await after.daily(now)
            assert after.current_run is not None
            assert _reserved_day(settings) == "2026-12-12"
        finally:
            await restarted.close()

    asyncio.run(scenario())
