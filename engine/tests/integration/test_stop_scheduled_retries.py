"""Task 800 (covers task 770): Stop everything spends scheduled retries."""

import asyncio
import logging
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from unittest.mock import Mock

import pytest

from maxd.api import run_launch, scheduled_retry
from maxd.api.run_launch import RunLauncher
from maxd.api.run_watchdogs import StopOutcome
from maxd.api.scheduled_retry import ScheduledRetry
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import ConversationStore, Run, RunStore, connect
from maxd.store.chat_queue import accept_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.run_resume import PendingRetry, pending_retries, scheduled_cut_off_candidates
from support import run_stop
from support.queue_errors import LogEvent
from support.run_lifecycle import only_run_id
from support.run_resume import runs_of
from support.run_stop import (
    HeldProvider,
    TryEndGate,
    WatchdogGate,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
)
from support.scheduler_fixture import FakeClock, wait_runs_ended
from support.waits import HANG_GUARD_SECONDS

_PROMPT = "Check the inbox"
_OTHER = "Other active chat"
_TEST_LIMIT = 0.53125


class RetryProbe(ScheduledRetry):
    @property
    def armed(self) -> frozenset[str]:
        return frozenset(self._timers)


class StopLauncher(RunLauncher):
    joined: asyncio.Event

    async def stop(self, run_id: str, *, reason: Literal["owner", "esc_stop"]) -> StopOutcome:
        self.joined.set()
        return await super().stop(run_id, reason=reason)

    @property
    def armed(self) -> frozenset[str]:
        assert isinstance(self._retry, RetryProbe)
        return self._retry.armed


class StopCase:
    def __init__(self, path: Path, patch: pytest.MonkeyPatch) -> None:
        self.settings = stop_settings(path)
        now = datetime.now(UTC)
        slot = now.replace(minute=now.minute // 15 * 15, second=0, microsecond=0)
        self.clock = FakeClock(slot.isoformat())
        self.provider = HeldProvider({_PROMPT, _OTHER}, False, False)
        self.watchdog = WatchdogGate(patch, _TEST_LIMIT)
        self.timer = WatchdogGate(patch, 15)
        patch.setattr(run_launch, "ScheduledRetry", RetryProbe)
        patch.setattr(run_stop, "RunLauncher", StopLauncher)
        patch.setattr(run_stop, "due_clock", lambda: self.clock.now)
        self.launcher = self.new_launcher()
        self.schedules = ScheduleStore(self.settings.database_path)
        self.schedule = self.schedules.create(
            ScheduleSpec(prompt=_PROMPT, kind="cron", cron="*/15 * * * *"),
            self.clock.now() - timedelta(minutes=10),
        )
        self.launcher.scheduled(DueSlot(self.schedule, self.clock.now()))
        self.run_id = only_run_id(self.settings)
        self.terminal = TryEndGate(patch, self.run_id, 0)

    def new_launcher(self) -> StopLauncher:
        launcher = stop_launcher(self.settings, self.provider, stop_limits(60, _TEST_LIMIT), None)
        assert isinstance(launcher, StopLauncher)
        launcher.joined = asyncio.Event()
        return launcher

    async def begin_timeout(self) -> None:
        await asyncio.wait_for(self.provider.started(_PROMPT).wait(), HANG_GUARD_SECONDS)
        self.watchdog.release.set()
        await self.terminal.wait_entered()
        self.watchdog.release.clear()

    async def timeout(self) -> PendingRetry:
        await self.begin_timeout()
        self.terminal.release.set()
        assert await self.launcher.stop(self.run_id, reason="owner") == "stopped"
        [claim] = pending_retries(self.settings.database_path)
        assert self.launcher.armed == {self.run_id}
        return claim

    async def lose_timer(self, patch: pytest.MonkeyPatch) -> None:
        def read_failed(_path: Path) -> list[PendingRetry]:
            raise sqlite3.OperationalError("pending retry read failed")

        logger = logging.getLogger(scheduled_retry.__name__)
        read_error = LogEvent("scheduled_retry_read_failed")
        logger.addHandler(read_error)
        try:
            with patch.context() as sub:
                sub.setattr(scheduled_retry, "pending_retries", read_failed)
                self.timer.release.set()
                await asyncio.wait_for(read_error.seen.wait(), HANG_GUARD_SECONDS)
                self.timer.release.clear()
        finally:
            logger.removeHandler(read_error)
        assert self.launcher.armed == frozenset()

    def schedule_runs(self) -> list[tuple[str, str, str | None]]:
        return [run for run in runs_of(self.settings) if run[2] == self.schedule.id]

    def assert_owner_spent(self, caplog: pytest.LogCaptureFixture) -> None:
        assert pending_retries(self.settings.database_path) == []
        assert self.schedule_runs() == [(self.run_id, "error", self.schedule.id)]
        recent = scheduled_cut_off_candidates(
            self.settings.database_path, self.clock.now() - timedelta(hours=1)
        )
        assert self.run_id not in recent
        [event] = [r for r in caplog.records if r.getMessage() == "scheduled_retry_cancelled"]
        assert event.__dict__["run_id"] == self.run_id
        assert event.__dict__["reason"] == "owner_stopped"
        assert self.launcher.armed == frozenset()
        assert run_events(self.settings, self.run_id) == [("error", "timed_out")]

    async def assert_next_slot_runs(self) -> None:
        await self.launcher.close()
        self.launcher = self.new_launcher()
        self.clock.value = self.clock.now().replace(second=0, microsecond=0) + timedelta(minutes=15)
        self.launcher.resume_queue()
        assert pending_retries(self.settings.database_path) == []
        assert self.schedule_runs() == [(self.run_id, "error", self.schedule.id)]
        self.timer.release.set()
        fresh = self.schedules.get(self.schedule.id)
        assert fresh is not None and fresh.enabled
        self.provider.release(_PROMPT)
        self.launcher.scheduled(DueSlot(fresh, self.clock.now()))
        await asyncio.wait_for(self.provider.completed(_PROMPT).wait(), HANG_GUARD_SECONDS)
        await wait_runs_ended(self.launcher.tasks)
        original, next_slot = self.schedule_runs()
        assert original == (self.run_id, "error", fresh.id)
        assert next_slot[1:] == ("done", fresh.id)
        assert self.provider.prompts.count(_PROMPT) == 2

    async def close(self) -> None:
        self.terminal.release.set()
        self.provider.release_all()
        await self.launcher.close()


def _fail_snapshot(patch: pytest.MonkeyPatch) -> None:
    original = RunStore.list_in_flight

    def broken(_store: RunStore) -> list[Run]:
        patch.setattr(RunStore, "list_in_flight", original)
        raise sqlite3.OperationalError("snapshot read failed")

    patch.setattr(RunStore, "list_in_flight", broken)


def _queue_unrelated(case: StopCase) -> str:
    path = case.settings.database_path
    chat = ConversationStore(path).create_conversation("Unrelated")
    waiting = accept_chat_message(path, chat.id, "Leave waiting", case.settings.provider, None, ())
    assert waiting is not None
    return waiting


def _assert_waiting(case: StopCase, run_id: str) -> None:
    run = RunStore(case.settings.database_path).get_run(run_id)
    assert run is not None and run.status == "queued"


@pytest.mark.parametrize(
    "mode", ["armed_future", "armed_due", "unarmed_due", "snapshot_failed", "spend_failed"]
)
def test_stop_everything_and_pending_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, mode: str
) -> None:
    """Tasks 770/800: spend existing claims, even on a failed snapshot, but surface write errors."""
    caplog.set_level(logging.INFO, logger=scheduled_retry.__name__)

    async def scenario() -> None:
        case = StopCase(tmp_path, monkeypatch)
        try:
            claim = await case.timeout()
            if mode == "spend_failed":
                failure = Mock(side_effect=sqlite3.OperationalError("stop retry write failed"))
                monkeypatch.setattr(
                    scheduled_retry, "stop_scheduled_retries", failure, raising=False
                )
                with pytest.raises(sqlite3.OperationalError, match="stop retry write failed"):
                    await case.launcher.stop_all()
                assert pending_retries(case.settings.database_path) == [claim]
                assert case.launcher.armed == {case.run_id} and not case.launcher.stopping()
                return
            if mode in ("unarmed_due", "snapshot_failed"):
                await case.lose_timer(monkeypatch)
            if mode == "snapshot_failed":
                waiting = _queue_unrelated(case)
                _fail_snapshot(monkeypatch)
                with pytest.raises(sqlite3.OperationalError, match="snapshot read failed"):
                    await case.launcher.stop_all()
                case.assert_owner_spent(caplog)
                case.clock.value = claim.due_at
                case.timer.release.set()
                _assert_waiting(case, waiting)
                assert case.provider.prompts == [_PROMPT]
                return
            if mode in ("armed_due", "unarmed_due"):
                case.clock.value = claim.due_at
            stopped: list[str] = []
            if mode == "armed_due":
                chat = ConversationStore(case.settings.database_path).create_conversation("Other")
                other = case.launcher.interactive(chat.id, _OTHER, None, ())
                assert other is not None
                await asyncio.wait_for(case.provider.started(_OTHER).wait(), HANG_GUARD_SECONDS)
                stopped.append(other)
            assert await case.launcher.stop_all() == stopped
            case.assert_owner_spent(caplog)
            await case.assert_next_slot_runs()
        finally:
            await case.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("lost_claim", [False, True])
def test_stop_everything_spends_the_claim_from_a_watchdog_it_joins(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    lost_claim: bool,
) -> None:
    """Task 800 review: Stop spends a joined watchdog retry, even if its claim failed."""
    caplog.set_level(logging.INFO, logger=scheduled_retry.__name__)

    async def scenario() -> None:
        case = StopCase(tmp_path, monkeypatch)
        stopping: asyncio.Task[list[str]] | None = None
        try:
            if lost_claim:
                failure = Mock(side_effect=sqlite3.OperationalError("watchdog claim write failed"))
                monkeypatch.setattr(scheduled_retry, "claim_scheduled_retry", failure)
            await case.begin_timeout()
            assert pending_retries(case.settings.database_path) == []
            stopping = asyncio.create_task(case.launcher.stop_all())
            await asyncio.wait_for(case.launcher.joined.wait(), HANG_GUARD_SECONDS)
            assert case.launcher.stopping() and not stopping.done()
            case.terminal.release.set()
            assert await asyncio.wait_for(stopping, HANG_GUARD_SECONDS) == [case.run_id]
            case.assert_owner_spent(caplog)
            await case.assert_next_slot_runs()
        finally:
            await case.close()
            if stopping is not None:
                await stopping

    asyncio.run(scenario())


@pytest.mark.parametrize("spend_fails", [False, True])
def test_failed_snapshot_arms_a_claim_committed_after_cancellation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spend_fails: bool
) -> None:
    """Task 800 follow-up: a genuinely unselected watchdog claim lost its timer."""

    async def scenario() -> None:
        ready, allow_claim = threading.Event(), threading.Event()
        claim = scheduled_retry.claim_scheduled_retry
        spend = ScheduledRetry.spend_for_stop

        def late_claim(path: Path, run_id: str, note: str, due_at: datetime) -> bool:
            ready.set()
            assert allow_claim.wait(HANG_GUARD_SECONDS)
            return claim(path, run_id, note, due_at)

        async def finish_claim_after_spend(retry: ScheduledRetry, ids: tuple[str, ...]) -> None:
            assert ids == ()
            if not spend_fails:
                await spend(retry, ids)
            assert pending_retries(case.settings.database_path) == []
            assert case.launcher.stopping()
            allow_claim.set()
            assert await case.launcher.stop(case.run_id, reason="owner") == "stopped"
            assert case.launcher.armed == frozenset()
            if spend_fails:
                _lock_spend_writer(monkeypatch)
                await spend(retry, ids)

        monkeypatch.setattr(scheduled_retry, "claim_scheduled_retry", late_claim)
        monkeypatch.setattr(ScheduledRetry, "spend_for_stop", finish_claim_after_spend)
        case = StopCase(tmp_path, monkeypatch)
        waiting = _queue_unrelated(case)
        try:
            await case.begin_timeout()
            case.terminal.release.set()
            assert await asyncio.to_thread(ready.wait, HANG_GUARD_SECONDS)
            _fail_snapshot(monkeypatch)
            expected = "locked" if spend_fails else "snapshot read failed"
            with pytest.raises(sqlite3.OperationalError, match=expected):
                await case.launcher.stop_all()
            [pending] = pending_retries(case.settings.database_path)
            assert pending.original_run_id == case.run_id
            assert case.launcher.armed == {case.run_id}
            assert case.provider.prompts == [_PROMPT]
            case.clock.value = pending.due_at
            case.provider.release(_PROMPT)
            case.timer.release.set()
            await asyncio.wait_for(case.provider.completed(_PROMPT).wait(), HANG_GUARD_SECONDS)
            await wait_runs_ended(case.launcher.tasks)
            _assert_waiting(case, waiting)
            assert case.provider.prompts == [_PROMPT, _PROMPT]
        finally:
            allow_claim.set()
            await case.close()

    asyncio.run(scenario())


def _lock_spend_writer(monkeypatch: pytest.MonkeyPatch) -> None:
    original = scheduled_retry.stop_scheduled_retries

    def no_wait(path: Path) -> sqlite3.Connection:
        connection = connect(path)
        connection.execute("PRAGMA busy_timeout = 0")
        return connection

    def locked(
        path: Path, ids: tuple[str, ...], provider: str, stopped_at: datetime
    ) -> tuple[str, ...]:
        with closing(connect(path)) as writer, writer, monkeypatch.context() as scope:
            writer.execute("BEGIN IMMEDIATE")
            scope.setattr("maxd.store.stop_scheduled_retries.connect", no_wait)
            return original(path, ids, provider, stopped_at)

    monkeypatch.setattr(scheduled_retry, "stop_scheduled_retries", locked)
