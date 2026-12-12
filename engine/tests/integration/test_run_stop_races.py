"""Stop races around a run's own finish, its terminal write and its push.

Review fixes for task 349: a stop landing while a scheduled run saves its
finished reply must not separate the committed outcome from its schedule
bookkeeping; a failed terminal write is retried once and a later stop can
still finish the run; the timeout push must not delay a joined stop or
shutdown; and stopping a queued run that starts at the same moment must
cancel the task that started. Gates hold each interleaving on events, not
sleeps.
"""

import asyncio
import logging
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from pytest import MonkeyPatch

from maxd.api import run_execute, run_launch
from maxd.api.run_launch import RunLauncher
from maxd.providers.base import Done, Error
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore, connect
from maxd.store.goals import ScheduleStore
from support.run_stop import (
    AppendGate,
    GetRunGate,
    HeldProvider,
    HeldPush,
    TryEndGate,
    WatchdogGate,
    WatchdogLog,
    entered,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
)
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
_DUE = datetime(2026, 12, 12, 9, 5, tzinfo=UTC)


def _scheduled_run(launcher: RunLauncher, settings: Settings, prompt: str) -> tuple[str, str]:
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt=prompt, kind="once", run_at=_DUE), _NOW
    )
    launcher.scheduled(DueSlot(schedule, _DUE))
    with connect(settings.database_path) as db:
        rows = db.execute("SELECT id FROM runs ORDER BY rowid").fetchall()
    assert len(rows) == 1
    return schedule.id, cast(str, rows[0][0])


def test_stop_during_a_scheduled_finish_still_records_the_outcome(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """A cancel after the reply commits must not skip the bookkeeping."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"check inbox"}, False, False)
        push = HeldPush()
        reads = GetRunGate(monkeypatch, True)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), push)
        finish_started = threading.Event()
        finish_release = threading.Event()
        finish_done = threading.Event()
        original_finish = run_launch.finish_existing_run

        def gated_finish(
            path: Path,
            run: Run,
            event: Error | Done,
            reply: str,
            items_json: str | None = None,
            items_schema: int | None = None,
        ) -> bool:
            finish_started.set()
            finish_release.wait(HANG_GUARD_SECONDS)
            result = original_finish(path, run, event, reply, items_json, items_schema)
            finish_done.set()
            return result

        monkeypatch.setattr(run_launch, "finish_existing_run", gated_finish)
        recorded: list[str] = []
        original_record = run_execute.record_schedule_outcome

        def counted_record(
            database_path: Path, record: Run, event: Done | Error, desktop_failure: bool
        ) -> int | None:
            recorded.append(record.id)
            return original_record(database_path, record, event, desktop_failure)

        monkeypatch.setattr(run_execute, "record_schedule_outcome", counted_record)
        terminal: TryEndGate | None = None
        try:
            schedule_id, run_id = _scheduled_run(launcher, settings, "check inbox")
            ScheduleStore(settings.database_path).record_failure(schedule_id)
            terminal = TryEndGate(monkeypatch, run_id, 0)
            await asyncio.wait_for(provider.started("check inbox").wait(), HANG_GUARD_SECONDS)
            provider.release("check inbox")
            assert await asyncio.to_thread(finish_started.wait, HANG_GUARD_SECONDS)

            stop = asyncio.create_task(launcher.stop(run_id))
            # As in the chat case: the stop cancels the run task while its
            # finished reply is being saved, then the save commits.
            assert await asyncio.to_thread(reads.entered.wait, HANG_GUARD_SECONDS)
            reads.release.set()
            await entered()
            finish_release.set()
            assert await asyncio.to_thread(finish_done.wait, HANG_GUARD_SECONDS)
            push.release.set()
            await terminal.wait_entered()
            terminal.release.set()

            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "finished"
            assert run_events(settings, run_id)[-1] == ("done", None)
            assert recorded == [run_id]
            assert push.calls == [run_id]
            schedule = ScheduleStore(settings.database_path).get(schedule_id)
            assert schedule is not None and schedule.consecutive_failures == 0
        finally:
            reads.release.set()
            finish_release.set()
            if terminal is not None:
                terminal.release.set()
            push.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("failures", [1, 2])
def test_a_failed_terminal_write_is_retried_and_a_later_stop_finishes(
    tmp_path: Path, monkeypatch: MonkeyPatch, caplog: pytest.LogCaptureFixture, failures: int
) -> None:
    """One store error is retried; two leave the run for a later stop."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        terminal = TryEndGate(monkeypatch, None, failures)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None)
            second = launcher.interactive(chat.id, "second", None)
            assert first is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)

            if failures == 1:
                assert await launcher.stop(first) == "stopped"
                assert terminal.calls == 2
            else:
                with (
                    caplog.at_level(logging.ERROR, logger="maxd.api.run_stop"),
                    pytest.raises(sqlite3.OperationalError),
                ):
                    await launcher.stop(first)
                assert terminal.calls == 2
                assert "run_stop_finalization_failed" in caplog.text
                run = RunStore(settings.database_path).get_run(first)
                assert run is not None and run.status == "running"
                assert provider.prompts == ["first"]
                assert await launcher.stop(first) == "stopped"
                assert terminal.calls == 3

            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "second"]
            assert run_events(settings, first) == [("error", "interrupted")]
        finally:
            terminal.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_joined_stop_and_close_do_not_wait_for_the_timeout_push(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The push is not part of ending a run: nobody joins it."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"check inbox"}, True, False)
        gate = AppendGate(monkeypatch)
        push = HeldPush()
        launcher = stop_launcher(settings, provider, stop_limits(60, 0.53125), push)
        watchdog = WatchdogGate(monkeypatch, 0.53125)
        watchdog_log = WatchdogLog()
        logger = logging.getLogger("maxd.api.run_watchdogs")
        logger.addHandler(watchdog_log)
        closed = False
        try:
            schedule_id, run_id = _scheduled_run(launcher, settings, "check inbox")
            await gate.wait_started()
            watchdog.release.set()
            await asyncio.wait_for(watchdog_log.fired.wait(), HANG_GUARD_SECONDS)
            stop = asyncio.create_task(launcher.stop(run_id))
            await entered()
            gate.release.set()

            await asyncio.wait_for(push.started.wait(), HANG_GUARD_SECONDS)
            await entered()
            assert stop.done(), "the joined stop waited for the push"
            assert await stop == "stopped"
            assert not push.completed.is_set()
            assert push.calls == [run_id]
            schedule = ScheduleStore(settings.database_path).get(schedule_id)
            assert schedule is not None and schedule.consecutive_failures == 1

            await asyncio.wait_for(launcher.close(), HANG_GUARD_SECONDS)
            closed = True
            assert push.cancelled.is_set()
            assert push.calls == [run_id]
        finally:
            watchdog.release.set()
            logger.removeHandler(watchdog_log)
            gate.release.set()
            push.release.set()
            provider.release_all()
            if not closed:
                await launcher.close()

    asyncio.run(scenario())


def test_stopping_a_queued_run_that_starts_at_the_same_moment(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The stop reads a queued run; the queue then starts it anyway.

    The terminal write is held while the first run finishes and the queue
    claims the second, so the write lands on a running task. The stop
    must cancel that task before it reports, and the queue must move on.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first", "second"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        terminal: TryEndGate | None = None
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None)
            second = launcher.interactive(chat.id, "second", None)
            third = launcher.interactive(chat.id, "third", None)
            assert first is not None and second is not None and third is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            terminal = TryEndGate(monkeypatch, second, 0)

            stop = asyncio.create_task(launcher.stop(second))
            await terminal.wait_entered()
            provider.release("first")
            await asyncio.wait_for(provider.started("second").wait(), HANG_GUARD_SECONDS)
            terminal.release.set()

            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
            assert provider.cancelled.is_set(), "the started task was never cancelled"
            await asyncio.wait_for(provider.completed("third").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "second", "third"]
            assert run_events(settings, second) == [("error", "interrupted")]
        finally:
            if terminal is not None:
                terminal.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
