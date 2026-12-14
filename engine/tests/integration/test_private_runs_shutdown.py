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
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from maxd.agent.run_tokens import RunTokens
from maxd.api.idea_generation import IdeaGeneration
from maxd.api.run_launch import EngineClosing, RunLauncher, RunToolAccess
from maxd.api.text_job import TextJob
from maxd.ideas.store import IdeaStore, Reservation
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.memory.consolidation import BACKUP_DIR_NAME, MemoryConsolidation
from maxd.memory.files import MEMORY_BUDGET_BYTES
from maxd.memory.writer import MemoryWriter
from maxd.run_error_detail import NOT_SAVED_MESSAGE
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import RunStore, connect
from maxd.store.goals import GoalStore
from maxd.store.memory_history import MemoryHistoryStore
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
            settings.data_dir,
            files,
            PolicyStore(settings.database_path),
            timedelta(hours=1),
            MemoryWriter.production(
                files,
                MemoryHistoryStore(settings.database_path),
                settings.data_dir / BACKUP_DIR_NAME,
            ),
        )
        access = RunToolAccess(
            "http://127.0.0.1:9/memory", RunTokens(), False, PolicyStore(settings.database_path)
        )
        consolidation.start_with(
            lambda snapshot: launcher.consolidate(access, snapshot),
            None,
            launcher.refuse_when_closing,
        )
        records = _Records()
        root = logging.getLogger("maxd")
        root.addHandler(records)
        try:
            await launcher.close()
            with pytest.raises(EngineClosing):
                _ = await ideas.refresh(datetime(2026, 12, 12, 10, 0, tzinfo=UTC))
            with pytest.raises(EngineClosing):
                _ = await ideas.start(datetime(2026, 12, 12, 10, 0, tzinfo=UTC), False)
            # Both refused before the day is taken: the ideas file is not written.
            assert not (settings.data_dir / "ideas.json").exists()
            await ideas.daily(datetime(2026, 12, 12, 10, 0, tzinfo=UTC))
            assert _reserved_day(settings) is None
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
            stored = RunStore(settings.database_path).list_events(run_id, 0)
            assert [event.data["message"] for event in stored if event.type == "error"] == [
                NOT_SAVED_MESSAGE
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


def _ideas_on(settings: Settings, store: IdeaStore, launcher: RunLauncher) -> IdeaGeneration:
    return IdeaGeneration(
        store,
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR),
        GoalStore(settings.database_path),
        launcher,
        SystemClock(),
        lambda: "Europe/Istanbul",
        lambda: "en-US",
    )


@dataclass(frozen=True, slots=True)
class _ClosingDuringReserve(IdeaStore):
    """An ideas store during whose slot write the engine begins to restart.

    The write runs on a worker thread; closing begins on the loop before that
    thread answers, which is the window a check before the write cannot cover."""

    begin_closing: Callable[[], None]
    loop: asyncio.AbstractEventLoop

    def reserve(self, day: date, manual: bool) -> Reservation:
        reservation = IdeaStore.reserve(self, day, manual)
        closed = threading.Event()

        def close() -> None:
            self.begin_closing()
            closed.set()

        _ = self.loop.call_soon_threadsafe(close)
        assert closed.wait(HANG_GUARD_SECONDS)
        return reservation


_NOON = datetime(2026, 12, 12, 10, 0, tzinfo=UTC)


def test_a_daily_ideas_check_refused_by_a_closing_engine_keeps_its_day(tmp_path: Path) -> None:
    """Task 436: a settings restart closes admission while the scheduler still
    ticks. A daily check in that window takes no day, so the engine that
    starts next makes today's ideas, once."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        _ = (tmp_path / "MEMORY.md").write_text("The owner likes tea.\n", encoding="utf-8")
        path = settings.data_dir / "ideas.json"

        restarting = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            restarting.begin_closing()
            await _ideas_on(settings, IdeaStore(path), restarting).daily(_NOON)
            assert _reserved_day(settings) is None
            assert _row_count(settings, "runs") == 0
        finally:
            await restarting.close()

        restarted = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            after = _ideas_on(settings, IdeaStore(path), restarted)
            await after.daily(_NOON)
            assert after.current_run is not None
            assert _reserved_day(settings) == "2026-12-12"
            # Once: neither this engine's next tick nor another reader of the
            # same file starts a second job for the day.
            await after.daily(_NOON + timedelta(minutes=1))
            await _ideas_on(settings, IdeaStore(path), restarted).daily(_NOON)
            assert _row_count(settings, "runs") == 1
        finally:
            await restarted.close()

    asyncio.run(scenario())


def test_a_restart_that_begins_during_the_slot_write_gives_the_day_back(tmp_path: Path) -> None:
    """Task 436: closing can begin while the daily check writes its slot on a
    worker thread. The refused check gives the day back, and the engine that
    starts next still makes today's ideas."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        _ = (tmp_path / "MEMORY.md").write_text("The owner likes tea.\n", encoding="utf-8")
        path = settings.data_dir / "ideas.json"

        restarting = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            store = _ClosingDuringReserve(
                path, restarting.begin_closing, asyncio.get_running_loop()
            )
            await _ideas_on(settings, store, restarting).daily(_NOON)
            assert _reserved_day(settings) is None
            assert _row_count(settings, "runs") == 0
        finally:
            await restarting.close()

        restarted = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            after = _ideas_on(settings, IdeaStore(path), restarted)
            await after.daily(_NOON)
            assert after.current_run is not None
            assert _reserved_day(settings) == "2026-12-12"
        finally:
            await restarted.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("earlier", [None, date(2026, 12, 11), date(2026, 12, 12)])
def test_a_refresh_refused_during_its_slot_write_leaves_the_day_as_it_was(
    tmp_path: Path, earlier: date | None
) -> None:
    """Task 436: a manual refresh that the restart refuses after its slot
    write puts back what the file held: nothing, an earlier day, or today
    when the daily check already ran."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        path = settings.data_dir / "ideas.json"
        if earlier is not None:
            assert IdeaStore(path).reserve(earlier, False).taken
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            store = _ClosingDuringReserve(path, launcher.begin_closing, asyncio.get_running_loop())
            with pytest.raises(EngineClosing):
                _ = await _ideas_on(settings, store, launcher).refresh(_NOON)
            assert _reserved_day(settings) == (None if earlier is None else earlier.isoformat())
            assert _row_count(settings, "runs") == 0
        finally:
            await launcher.close()

    asyncio.run(scenario())


def test_a_tidy_refused_during_shutdown_leaves_no_backup(tmp_path: Path) -> None:
    """Task 471 item 3: the refusal comes before the backup is written."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        files = MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR)
        memory = "The owner likes tea.\n" * (MEMORY_BUDGET_BYTES // 20 + 1)
        _ = (tmp_path / "MEMORY.md").write_text(memory, encoding="utf-8")
        consolidation = MemoryConsolidation(
            settings.data_dir,
            files,
            PolicyStore(settings.database_path),
            timedelta(hours=1),
            MemoryWriter.production(
                files,
                MemoryHistoryStore(settings.database_path),
                settings.data_dir / BACKUP_DIR_NAME,
            ),
        )
        access = RunToolAccess(
            "http://127.0.0.1:9/memory", RunTokens(), False, PolicyStore(settings.database_path)
        )
        consolidation.start_with(
            lambda snapshot: launcher.consolidate(access, snapshot),
            None,
            launcher.refuse_when_closing,
        )
        await launcher.close()
        consolidation.changed(len(memory.encode()))
        backups = tmp_path / BACKUP_DIR_NAME
        assert not backups.exists() or list(backups.iterdir()) == []
        assert _row_count(settings, "runs") == 0
        assert provider.prompts == []

    asyncio.run(scenario())
