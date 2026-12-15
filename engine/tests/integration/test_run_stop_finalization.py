"""A stop ends a run exactly once, even if the Stop request dies (task 349).

Owner hardening pass findings 3 and 6: ``RunLauncher._end`` used to cancel
the run task and write the terminal event inside the Stop request's own
coroutine, so cancelling that request left the run ``running`` with no task
and a blocked chat queue; overlapping stops each cancelled the run task
again, which could cut its cleanup short while an event write was pending.
These tests hold event writes and cancellations on events and barriers, not
sleeps, so each interleaving is the one named.
"""

import asyncio
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.api.run_watchdogs import StopOutcome
from maxd.providers.base import Done, Error
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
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
    wait_cancelling,
)
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
_DUE = datetime(2026, 12, 12, 9, 5, tzinfo=UTC)


def test_cancelled_stop_still_ends_the_run_and_advances_the_queue(tmp_path: Path) -> None:
    """Finding 3: the Stop request dies after cancelling the run task."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, True)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None, ())
            second = launcher.interactive(chat.id, "second", None, ())
            assert first is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)

            stop = asyncio.create_task(launcher.stop(first, reason="owner"))
            # The run task is unwinding; kill the Stop request itself now.
            await asyncio.wait_for(provider.cancelled.wait(), HANG_GUARD_SECONDS)
            stop.cancel()
            with pytest.raises(asyncio.CancelledError):
                await stop
            provider.cancel_release.set()

            # The queued message still runs, behind exactly one terminal event.
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "second"]
            assert run_events(settings, first) == [("error", "interrupted")]
            assert run_events(settings, second)[-1] == ("done", None)
            run = RunStore(settings.database_path).get_run(first)
            assert run is not None and run.status == "error"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_overlapping_stops_join_one_finalization(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """Finding 6: three stops while an event write is pending cancel once.

    The write is held until every stop has had its chance to cancel: on
    main each stop read the run itself and cancelled again, so the second
    cancel cut the run's cleanup short and the delta landed after the
    terminal event. A two-thread executor makes that order deterministic
    without sleeps: the held write occupies one thread, so every other
    store call queues first-in-first-out on the second, and a sentinel
    queued after the stops entered runs only once each stop's own read
    has run. Joined stops never read the run, so the count tells the two
    designs apart and the held write is released at the matching point:
    after the terminal write on main, at once when the stops joined.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, True, False)
        gate = AppendGate(monkeypatch)
        reads = GetRunGate(monkeypatch, False)
        terminal = TryEndGate(monkeypatch, None, 0)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        executor = ThreadPoolExecutor(max_workers=2)
        asyncio.get_running_loop().set_default_executor(executor)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await gate.wait_started()
            run_task = next(iter(launcher.tasks))

            stops = [asyncio.create_task(launcher.stop(run_id, reason="owner")) for _ in range(3)]
            await entered()
            await asyncio.to_thread(lambda: None)
            if reads.calls == 3:
                # Main: every stop read the run and cancels it again; let
                # the terminal write commit before the delta may land.
                await terminal.wait_committed()
            gate.release.set()
            outcomes = await asyncio.wait_for(asyncio.gather(*stops), HANG_GUARD_SECONDS)

            assert run_events(settings, run_id) == [
                ("text_delta", None),
                ("error", "interrupted"),
            ]
            # Joined callers share the first caller's outcome; a stop that
            # arrives after the finalization still reports ``finished``.
            assert outcomes == ["stopped", "stopped", "stopped"]
            assert run_task.cancelling() == 1
            assert await launcher.stop(run_id, reason="owner") == "finished"
            assert await launcher.stop("missing", reason="owner") == "unknown"
        finally:
            gate.release.set()
            terminal.release.set()
            provider.release_all()
            await launcher.close()
            executor.shutdown(wait=False)

    asyncio.run(scenario())


def test_stop_racing_a_natural_finish_reports_finished(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The run's own terminal event wins; the stop adds no second one.

    The stop cancels the run task while its finished reply is being saved,
    so the cancelled task never advances the queue itself: whoever cancels
    the task owns the advance, and the queued message still runs.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        reads = GetRunGate(monkeypatch, True)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        finalize_started = threading.Event()
        finalize_release = threading.Event()
        finalize_done = threading.Event()
        original_finish = run_launch.finish_chat_message

        def gated_finish(
            path: Path,
            run: Run,
            event: Error | Done,
            reply: str,
            items_json: str | None = None,
            items_schema: int | None = None,
            tool_digest: str | None = None,
        ) -> bool:
            finalize_started.set()
            finalize_release.wait(HANG_GUARD_SECONDS)
            result = original_finish(path, run, event, reply, items_json, items_schema, tool_digest)
            finalize_done.set()
            return result

        monkeypatch.setattr(run_launch, "finish_chat_message", gated_finish)
        end_started = threading.Event()
        end_release = threading.Event()
        original_end = RunStore.try_end_run

        def gated_end(store: RunStore, run_id: str, event: Error) -> bool:
            end_started.set()
            end_release.wait(HANG_GUARD_SECONDS)
            return original_end(store, run_id, event)

        monkeypatch.setattr(RunStore, "try_end_run", gated_end)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            second = launcher.interactive(chat.id, "second", None, ())
            assert run_id is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            run_task = next(iter(launcher.tasks))
            provider.release("first")
            assert await asyncio.to_thread(finalize_started.wait, HANG_GUARD_SECONDS)

            stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
            # The finalization has read the run and cancels its task while
            # the finished reply is still being saved; only then may the
            # save commit. The terminal write follows the cancelled task.
            assert await asyncio.to_thread(reads.entered.wait, HANG_GUARD_SECONDS)
            reads.release.set()
            # Force the order this test names: the finalization has
            # cancelled the run task before the save may commit. The
            # get_run result returns through call_soon_threadsafe, so
            # yielding once would not prove the cancel landed.
            await wait_cancelling(run_task)
            finalize_release.set()
            assert await asyncio.to_thread(finalize_done.wait, HANG_GUARD_SECONDS)
            assert await asyncio.to_thread(end_started.wait, HANG_GUARD_SECONDS)
            end_release.set()

            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "finished"
            assert run_events(settings, run_id) == [("text_delta", None), ("done", None)]
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "second"]
            assert run_events(settings, second)[-1] == ("done", None)
        finally:
            reads.release.set()
            finalize_release.set()
            end_release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["chat", "scheduled"])
@pytest.mark.parametrize("owner_first", [True, False])
def test_watchdog_and_owner_stop_overlap_first_caller_wins(
    tmp_path: Path, monkeypatch: MonkeyPatch, kind: str, owner_first: bool
) -> None:
    """Findings 3 and 6: the first of owner stop / watchdog decides the event.

    The scheduled bookkeeping runs at most once, and only when the timeout
    won: an owner stop that joined a timeout still counts the failure, and a
    timeout that joined an owner stop counts nothing.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        prompt = "first" if kind == "chat" else "check inbox"
        provider = HeldProvider({prompt}, True, False)
        gate = AppendGate(monkeypatch)
        limits = stop_limits(0.53125, 60) if kind == "chat" else stop_limits(60, 0.53125)
        push = HeldPush()
        launcher = stop_launcher(settings, provider, limits, push)
        watchdog = WatchdogGate(monkeypatch, 0.53125)
        watchdog_log = WatchdogLog()
        logger = logging.getLogger("maxd.api.run_watchdogs")
        logger.addHandler(watchdog_log)
        schedule_id: str | None = None
        try:
            if kind == "chat":
                chat = ConversationStore(settings.database_path).create_conversation("chat")
                run_id = launcher.interactive(chat.id, prompt, None, ())
                assert run_id is not None
            else:
                schedule = ScheduleStore(settings.database_path).create(
                    ScheduleSpec(prompt=prompt, kind="once", run_at=_DUE), _NOW
                )
                schedule_id = schedule.id
                launcher.scheduled(DueSlot(schedule, _DUE))
                with connect(settings.database_path) as db:
                    rows = db.execute("SELECT id FROM runs ORDER BY rowid").fetchall()
                assert len(rows) == 1
                run_id = cast(str, rows[0][0])
            await gate.wait_started()
            run_task = next(iter(launcher.tasks))

            stop: asyncio.Task[StopOutcome] | None = None
            if owner_first:
                stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
                await entered()
                watchdog.release.set()
                await asyncio.wait_for(watchdog_log.fired.wait(), HANG_GUARD_SECONDS)
            else:
                watchdog.release.set()
                await asyncio.wait_for(watchdog_log.fired.wait(), HANG_GUARD_SECONDS)
                stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
                await entered()
            gate.release.set()

            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
            assert run_task.cancelling() == 1
            code = "interrupted" if owner_first else "timed_out"
            assert run_events(settings, run_id) == [("text_delta", None), ("error", code)]
            if schedule_id is not None:
                schedule = ScheduleStore(settings.database_path).get(schedule_id)
                assert schedule is not None
                assert schedule.consecutive_failures == (0 if owner_first else 1)
            # One timeout push, only for a schedule and only when the
            # timeout won; the joined caller adds none.
            timeout_won = schedule_id is not None and not owner_first
            assert push.calls == ([run_id] if timeout_won else [])
        finally:
            watchdog.release.set()
            logger.removeHandler(watchdog_log)
            gate.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_stop_all_joins_a_concurrent_stop(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """Finding 6: the kill switch and a single stop share one finalization."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, True, False)
        gate = AppendGate(monkeypatch)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await gate.wait_started()

            stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
            await entered()
            stop_all = asyncio.create_task(launcher.stop_all())
            await entered()
            gate.release.set()

            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
            assert await asyncio.wait_for(stop_all, HANG_GUARD_SECONDS) == [run_id]
            assert run_events(settings, run_id) == [
                ("text_delta", None),
                ("error", "interrupted"),
            ]
        finally:
            gate.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_close_waits_for_a_finalization_in_flight(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """Finding 3: shutdown neither re-cancels the run nor abandons its stop."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, True, False)
        gate = AppendGate(monkeypatch)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        closed = False
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await gate.wait_started()
            run_task = next(iter(launcher.tasks))

            stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
            await entered()
            close = asyncio.create_task(launcher.close())
            await entered()
            gate.release.set()

            await asyncio.wait_for(close, HANG_GUARD_SECONDS)
            closed = True
            # Close returned only after the terminal state was durable.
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
            provider.release_all()
            if not closed:
                await launcher.close()

    asyncio.run(scenario())
