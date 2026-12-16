"""Stop-all, shutdown and per-chat queues: the owner's queue invariants.

Task 411 (audit M24 part 1 and the guards the audit listed as untested):
a failing stop inside stop-all stops the rest of the snapshot and starts
nothing from it; stop-all ends the queued messages of every chat; close()
starts no queued message; two chats queue independently; and a timeout
racing a natural finish leaves the run finished. Real SQLite, gates on
events, no sleeps.
"""

import asyncio
import logging
import sqlite3
import threading
from pathlib import Path

from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.providers.base import Done, Error
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from support.run_stop import (
    HeldProvider,
    TryEndGate,
    WatchdogLog,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
    wait_cancelling,
)
from support.waits import HANG_GUARD_SECONDS


class FirstWatchdogGate:
    """Holds the first watchdog timer of ``limit`` seconds until released.

    Later timers of the same limit never fire, so only the first run can
    time out, however slow the runner is.
    """

    def __init__(self, monkeypatch: MonkeyPatch, limit: float) -> None:
        self.release = asyncio.Event()
        self._calls = 0
        original = asyncio.sleep

        async def gated[T](delay: float, result: T | None = None) -> T | None:
            if delay == limit:
                self._calls += 1
                if self._calls == 1:
                    await self.release.wait()
                else:
                    await asyncio.Event().wait()
                return result
            return await original(delay, result)

        monkeypatch.setattr(asyncio, "sleep", gated)


def _status(settings: Settings, run_id: str) -> str:
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    return run.status


def _terminal_count(settings: Settings, run_id: str) -> int:
    return sum(1 for kind, _ in run_events(settings, run_id) if kind in ("done", "error"))


def _accept(launcher: run_launch.RunLauncher, conversation_id: str, text: str) -> str:
    run_id = launcher.interactive(conversation_id, text, None, ())
    assert run_id is not None
    return run_id


def test_stop_all_with_a_failing_stop_starts_nothing_from_its_snapshot(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first", "third"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        conversations = ConversationStore(settings.database_path)
        x = conversations.create_conversation("x")
        y = conversations.create_conversation("y")
        try:
            first = _accept(launcher, x.id, "first")
            second = _accept(launcher, x.id, "second")
            third = _accept(launcher, y.id, "third")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.started("third").wait(), HANG_GUARD_SECONDS)
            original = RunStore.try_end_run

            def failing(store: RunStore, run_id: str, event: Error) -> bool:
                if run_id == second:
                    raise sqlite3.OperationalError("disk I/O error")
                return original(store, run_id, event)

            monkeypatch.setattr(RunStore, "try_end_run", failing)
            outcome = await asyncio.gather(launcher.stop_all(), return_exceptions=True)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)

            assert run_events(settings, first) == [("error", "interrupted")]
            assert run_events(settings, third) == [("error", "interrupted")]
            assert _status(settings, second) == "queued"
            assert sorted(provider.prompts) == ["first", "third"]
            error = outcome[0]
            assert isinstance(error, run_launch.StopAllIncomplete)
            assert error.run_ids == (second,)
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_stop_all_stops_queued_messages_of_every_chat(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"a1", "b1"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        conversations = ConversationStore(settings.database_path)
        x = conversations.create_conversation("x")
        y = conversations.create_conversation("y")
        try:
            a1 = _accept(launcher, x.id, "a1")
            a2 = _accept(launcher, x.id, "a2")
            b1 = _accept(launcher, y.id, "b1")
            b2 = _accept(launcher, y.id, "b2")
            await asyncio.wait_for(provider.started("a1").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.started("b1").wait(), HANG_GUARD_SECONDS)
            gate = TryEndGate(monkeypatch, a1, 0)
            stop_all = asyncio.create_task(launcher.stop_all())
            await gate.wait_entered()
            # Accepted after the snapshot: not stopped, and it runs once stop-all ends.
            late = _accept(launcher, y.id, "late")
            gate.release.set()

            assert await asyncio.wait_for(stop_all, HANG_GUARD_SECONDS) == [a1, a2, b1, b2]
            await asyncio.wait_for(provider.completed("late").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            for run_id in (a1, a2, b1, b2):
                assert run_events(settings, run_id) == [("error", "interrupted")]
            assert run_events(settings, late)[-1] == ("done", None)
            # The two chats start in either order.
            assert sorted(provider.prompts[:2]) == ["a1", "b1"]
            assert provider.prompts[2:] == ["late"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_cancelled_stop_all_still_stops_its_snapshot_and_starts_nothing(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 470: cancelling the stop-everything request abandons only it.

    Seen while fixing task 411: the loop resumed the queue from its
    ``finally``, so a request cancelled while one stop was held let the
    held chat's waiting message start once that stop finished, and the
    chats the loop had not reached kept running. The remaining stops
    finish shielded from the request's cancellation instead, as a
    single stop's finalization already does.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"a1", "b1"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        conversations = ConversationStore(settings.database_path)
        x = conversations.create_conversation("x")
        y = conversations.create_conversation("y")
        entered = threading.Event()
        release = threading.Event()
        all_stopped = asyncio.Event()
        loop = asyncio.get_running_loop()
        stopped: set[str] = set()
        lock = threading.Lock()
        original = RunStore.try_end_run
        snapshot: set[str] = set()

        def gated(store: RunStore, run_id: str, event: Error) -> bool:
            if run_id == held[0]:
                entered.set()
                release.wait(HANG_GUARD_SECONDS)
            result = original(store, run_id, event)
            if result:
                with lock:
                    stopped.add(run_id)
                    if stopped >= snapshot:
                        loop.call_soon_threadsafe(all_stopped.set)
            return result

        monkeypatch.setattr(RunStore, "try_end_run", gated)
        held: list[str] = []
        try:
            a1 = _accept(launcher, x.id, "a1")
            a2 = _accept(launcher, x.id, "a2")
            b1 = _accept(launcher, y.id, "b1")
            b2 = _accept(launcher, y.id, "b2")
            held.append(a1)
            snapshot.update((a1, a2, b1, b2))
            await asyncio.wait_for(provider.started("a1").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.started("b1").wait(), HANG_GUARD_SECONDS)
            a2_completed = provider.completed("a2")
            stop_all = asyncio.create_task(launcher.stop_all())
            assert await asyncio.to_thread(entered.wait, HANG_GUARD_SECONDS)
            stop_all.cancel()
            outcome = await asyncio.gather(stop_all, return_exceptions=True)
            assert isinstance(outcome[0], asyncio.CancelledError)
            release.set()
            # Whichever comes first decides: the waiting message starting
            # (the bug) or every run in the snapshot reaching its stop.
            waits = {
                asyncio.create_task(a2_completed.wait()),
                asyncio.create_task(all_stopped.wait()),
            }
            done, pending = await asyncio.wait(
                waits, timeout=HANG_GUARD_SECONDS, return_when=asyncio.FIRST_COMPLETED
            )
            for wait in pending:
                wait.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            assert done
            assert sorted(provider.prompts) == ["a1", "b1"]
            assert all_stopped.is_set()
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            for run_id in (a1, a2, b1, b2):
                assert run_events(settings, run_id) == [("error", "interrupted")]
        finally:
            release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_close_with_a_queued_message_starts_nothing(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            _ = _accept(launcher, chat.id, "first")
            second = _accept(launcher, chat.id, "second")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            await launcher.close()
            assert _status(settings, second) == "queued"
            assert provider.prompts == ["first"]
            assert not launcher.tasks
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_two_chats_queue_independently(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"a1", "b1"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        conversations = ConversationStore(settings.database_path)
        one = conversations.create_conversation("one")
        two = conversations.create_conversation("two")
        try:
            a1 = _accept(launcher, one.id, "a1")
            a2 = _accept(launcher, one.id, "a2")
            b1 = _accept(launcher, two.id, "b1")
            b2 = _accept(launcher, two.id, "b2")
            await asyncio.wait_for(provider.started("a1").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.started("b1").wait(), HANG_GUARD_SECONDS)
            assert await launcher.stop(a1, reason="owner") == "stopped"
            await asyncio.wait_for(provider.completed("a2").wait(), HANG_GUARD_SECONDS)
            assert _status(settings, b1) == "running"
            assert _status(settings, b2) == "queued"
            provider.release("b1")
            await asyncio.wait_for(provider.completed("b2").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            # The two chats start in either order.
            assert sorted(provider.prompts[:2]) == ["a1", "b1"]
            assert provider.prompts[2:] == ["a2", "b2"]
            assert run_events(settings, a1) == [("error", "interrupted")]
            for run_id in (a2, b1, b2):
                assert run_events(settings, run_id)[-1] == ("done", None)
            for run_id in (a1, a2, b1, b2):
                assert _terminal_count(settings, run_id) == 1
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_timeout_racing_a_natural_finish_reports_finished(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The run's own commit wins over a watchdog that fires during it.

    The watchdog cancels the run task while its finished reply is being
    saved; the save still commits, the timeout adds no second terminal
    event, and the queued message runs.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        limit = 0.53125
        launcher = stop_launcher(settings, provider, stop_limits(limit, 60), None)
        watchdog = FirstWatchdogGate(monkeypatch, limit)
        watchdog_log = WatchdogLog()
        logger = logging.getLogger("maxd.api.run_watchdogs")
        logger.addHandler(watchdog_log)
        finish_started = threading.Event()
        finish_release = threading.Event()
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
            if run.id == first_box[0]:
                finish_started.set()
                finish_release.wait(HANG_GUARD_SECONDS)
            return original_finish(path, run, event, reply, items_json, items_schema, tool_digest)

        first_box: list[str] = []
        monkeypatch.setattr(run_launch, "finish_chat_message", gated_finish)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = _accept(launcher, chat.id, "first")
            first_box.append(first)
            second = _accept(launcher, chat.id, "second")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            run_task = next(iter(launcher.tasks))
            provider.release("first")
            assert await asyncio.to_thread(finish_started.wait, HANG_GUARD_SECONDS)
            watchdog.release.set()
            await asyncio.wait_for(watchdog_log.fired.wait(), HANG_GUARD_SECONDS)
            await wait_cancelling(run_task)
            finish_release.set()

            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert run_events(settings, first) == [("text_delta", None), ("done", None)]
            assert run_events(settings, second)[-1] == ("done", None)
            assert _terminal_count(settings, second) == 1
            assert provider.prompts == ["first", "second"]
        finally:
            watchdog.release.set()
            finish_release.set()
            logger.removeHandler(watchdog_log)
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
