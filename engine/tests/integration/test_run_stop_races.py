"""Stop races around a run's own finish, its terminal write and shutdown.

Review fixes for task 349: a stop landing while a scheduled run saves its
finished reply must not separate the committed outcome from its schedule
bookkeeping; a failed terminal write is retried once, a write that
commits then raises still counts as this stop's, and a later stop can
still finish the run; a stop arriving while shutdown is already waiting
is waited for, not cancelled a second time; and stopping a queued run
that starts at the same moment must cancel the task that started. Gates
hold each interleaving on events, not sleeps.
"""

import asyncio
import logging
import sqlite3
import threading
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
from support.run_lifecycle import DUE as _DUE
from support.run_lifecycle import NOW as _NOW
from support.run_stop import (
    AppendGate,
    GetRunGate,
    HeldProvider,
    HeldPush,
    TryEndGate,
    WatchdogGate,
    entered,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
    wait_cancelling,
)
from support.waits import HANG_GUARD_SECONDS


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
            tool_digest: str | None = None,
        ) -> bool:
            finish_started.set()
            finish_release.wait(HANG_GUARD_SECONDS)
            result = original_finish(path, run, event, reply, items_json, items_schema, tool_digest)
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
            run_task = next(iter(launcher.tasks))
            provider.release("check inbox")
            assert await asyncio.to_thread(finish_started.wait, HANG_GUARD_SECONDS)

            stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
            # As in the chat case: the stop cancels the run task while its
            # finished reply is being saved, then the save commits.
            assert await asyncio.to_thread(reads.entered.wait, HANG_GUARD_SECONDS)
            reads.release.set()
            # Force the order this test names: the finalization has
            # cancelled the run task before the save may commit. The
            # get_run result returns through call_soon_threadsafe, so
            # yielding once would not prove the cancel landed, and
            # under load the finish could commit first.
            await wait_cancelling(run_task)
            finish_release.set()
            assert await asyncio.to_thread(finish_done.wait, HANG_GUARD_SECONDS)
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
            first = launcher.interactive(chat.id, "first", None, ())
            second = launcher.interactive(chat.id, "second", None, ())
            assert first is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)

            if failures == 1:
                assert await launcher.stop(first, reason="owner") == "stopped"
                assert terminal.calls == 2
            else:
                with (
                    caplog.at_level(logging.ERROR, logger="maxd.api.run_stop"),
                    pytest.raises(sqlite3.OperationalError),
                ):
                    await launcher.stop(first, reason="owner")
                assert terminal.calls == 2
                assert "run_stop_finalization_failed" in caplog.text
                run = RunStore(settings.database_path).get_run(first)
                assert run is not None and run.status == "running"
                assert provider.prompts == ["first"]
                assert await launcher.stop(first, reason="owner") == "stopped"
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
            first = launcher.interactive(chat.id, "first", None, ())
            second = launcher.interactive(chat.id, "second", None, ())
            third = launcher.interactive(chat.id, "third", None, ())
            assert first is not None and second is not None and third is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            terminal = TryEndGate(monkeypatch, second, 0)

            stop = asyncio.create_task(launcher.stop(second, reason="owner"))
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


def test_a_timeout_whose_terminal_write_commits_then_raises_counts(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The retry's False is this stop's own commit, not a natural finish.

    The first ``try_end_run`` commits the ``timed_out`` event and then
    raises; reading the retry's ``False`` as ``finished`` reported the
    wrong outcome and skipped the schedule failure streak and its push
    (round 2 review).
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"check inbox"}, False, False)
        push = HeldPush()
        launcher = stop_launcher(settings, provider, stop_limits(60, 0.53125), push)
        watchdog = WatchdogGate(monkeypatch, 0.53125)
        original = RunStore.try_end_run
        calls = 0

        def commit_then_raise(store: RunStore, run_id: str, event: Error) -> bool:
            nonlocal calls
            calls += 1
            result = original(store, run_id, event)
            if calls == 1:
                raise sqlite3.OperationalError("committed, then failed")
            return result

        monkeypatch.setattr(RunStore, "try_end_run", commit_then_raise)
        try:
            schedule_id, run_id = _scheduled_run(launcher, settings, "check inbox")
            await asyncio.wait_for(provider.started("check inbox").wait(), HANG_GUARD_SECONDS)
            watchdog.release.set()

            # The timeout push is requested only when the timeout won,
            # and at most once; the streak counts the same win.
            async def pushed() -> None:
                while push.calls != [run_id]:
                    await entered()

            await asyncio.wait_for(pushed(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(
                asyncio.gather(*launcher.tasks, return_exceptions=True), HANG_GUARD_SECONDS
            )
            assert calls == 2
            assert run_events(settings, run_id) == [("error", "timed_out")]
            schedule = ScheduleStore(settings.database_path).get(schedule_id)
            assert schedule is not None and schedule.consecutive_failures == 1
            assert push.calls == [run_id]
        finally:
            watchdog.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_stop_arriving_while_close_waits_is_waited_for(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Shutdown is already waiting when the stop arrives (round 2 review).

    ``close()`` cancelled the run task and is gathering it while its
    event write is held. The stop that arrives then must not cancel
    the task a second time, and ``close()`` must return only after
    that stop's finalization is durable.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, True, False)
        gate = AppendGate(monkeypatch)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        terminal: TryEndGate | None = None
        closed = False
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await gate.wait_started()
            run_task = next(iter(launcher.tasks))
            terminal = TryEndGate(monkeypatch, run_id, 0)

            close = asyncio.create_task(launcher.close())
            # Shutdown cancelled the run task and waits on its held write.
            await wait_cancelling(run_task)
            await entered()
            stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
            await entered()
            gate.release.set()

            # The finalization's terminal write is held: neither the
            # stop nor close may return before it is durable.
            await terminal.wait_entered()
            await entered()
            assert not stop.done()
            assert not close.done(), "close returned before the stop was durable"
            terminal.release.set()

            await asyncio.wait_for(close, HANG_GUARD_SECONDS)
            closed = True
            run = RunStore(settings.database_path).get_run(run_id)
            assert run is not None and run.status == "error"
            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
            assert run_task.cancelling() == 1
            assert run_events(settings, run_id) == [
                ("text_delta", None),
                ("error", "interrupted"),
            ]
        finally:
            gate.release.set()
            if terminal is not None:
                terminal.release.set()
            provider.release_all()
            if not closed:
                await launcher.close()

    asyncio.run(scenario())
