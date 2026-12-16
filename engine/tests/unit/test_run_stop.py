"""Who cancelled the run task decides whether a stop cancels it (task 349).

Shutdown cancels every run task it can see and records the ones it
cancelled; a stop that arrives after that list was taken starts a
finalization for an already-cancelling task and must not cancel it
again, which could cut its cleanup short. But ``task.cancelling()`` is
also non-zero while an ``asyncio.timeout`` inside the run task is
expiring: skipping the cancel then lets the timeout uncancel itself,
the run streams on, and the owner Stop is silently ignored (round 2
review probe). The finalization asks who cancelled, never how many.
"""

import asyncio
import sqlite3
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch

from maxd.api.run_stop import RunStopper
from maxd.providers.base import Error
from maxd.run_error_detail import INTERRUPTED_MESSAGE
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.chat_queue import accept_chat_message
from support.run_stop import entered, stop_settings
from support.waits import HANG_GUARD_SECONDS


class CountingTask(asyncio.Task[None]):
    """A run task that records every cancel request, even after it ends."""

    def __init__(self, coro: Coroutine[object, object, None]) -> None:
        super().__init__(coro)
        self.cancel_calls = 0

    def cancel(self, msg: object = None) -> bool:
        self.cancel_calls += 1
        return super().cancel(cast(str | None, msg))


async def _timed_out(run: Run, event: Error) -> None:
    raise AssertionError("an owner stop never feeds the schedule streak")


def _stopper(
    database_path: Path,
    task: asyncio.Task[None],
    shutdown_cancelled: Callable[[asyncio.Task[None]], bool],
    advanced: list[str],
) -> RunStopper:
    return RunStopper(
        database_path,
        lambda _run_id: task,
        shutdown_cancelled,
        lambda _run_id: None,
        advanced.append,
        _timed_out,
        lambda _run_id: None,
    )


def test_a_finalization_does_not_cancel_a_shutdown_cancelled_task(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = accept_chat_message(settings.database_path, chat.id, "first", "fixture", None, ())
        assert run_id is not None
        started = asyncio.Event()
        release = asyncio.Event()

        async def held() -> None:
            started.set()
            try:
                await release.wait()
            except asyncio.CancelledError:
                await release.wait()
                raise

        task = CountingTask(held())
        advanced: list[str] = []
        shutdown_cancelled: set[asyncio.Task[None]] = set()
        stopper = _stopper(settings.database_path, task, shutdown_cancelled.__contains__, advanced)
        await asyncio.wait_for(started.wait(), HANG_GUARD_SECONDS)
        # Shutdown got there first: it records the task, then cancels it once.
        shutdown_cancelled.add(task)
        task.cancel()
        await asyncio.sleep(0)
        assert task.cancelling() == 1

        stop = asyncio.create_task(
            stopper.end(run_id, Error(code="interrupted", message="Stopped."))
        )
        release.set()
        assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
        assert task.cancel_calls == 1
        assert advanced == [chat.id]
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None and run.status == "error"

    asyncio.run(scenario())


def test_a_stop_during_an_expiring_inner_timeout_still_cancels(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The reviewer's probe: the stop lands in the timeout's own iteration.

    The run task sits inside an ``asyncio.timeout`` that is expiring, so
    ``cancelling()`` is 1 when the finalization looks, but shutdown did
    not cancel it. Reading ``cancelling()`` there (acb02989) skipped the
    stop's cancel, the timeout uncancelled itself and raised
    ``TimeoutError`` inside the run, and the run streamed on while the
    stop waited. The finalization's store read is held on a future so
    its result and the timeout callback land in the same loop iteration,
    the finalization first, exactly as in the probe.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = accept_chat_message(settings.database_path, chat.id, "first", "fixture", None, ())
        assert run_id is not None
        run = RunStore(settings.database_path).get_run(run_id)
        assert run is not None
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        release = asyncio.Event()
        survived = asyncio.Event()
        timeouts: list[asyncio.Timeout] = []

        async def held() -> None:
            try:
                async with asyncio.timeout_at(loop.time() + 60) as timeout:
                    timeouts.append(timeout)
                    started.set()
                    await release.wait()
            except TimeoutError:
                # The inner timeout expired and the run streams on.
                survived.set()
                await release.wait()

        task = CountingTask(held())
        advanced: list[str] = []
        stopper = _stopper(settings.database_path, task, lambda _task: False, advanced)
        read_result: asyncio.Future[Run | None] = loop.create_future()

        async def gated_to_thread(func: Callable[..., object], *args: object) -> object:
            if getattr(func, "__name__", "") == "get_run":
                return await read_result
            return func(*args)

        monkeypatch.setattr(asyncio, "to_thread", gated_to_thread)
        await asyncio.wait_for(started.wait(), HANG_GUARD_SECONDS)
        stop = asyncio.create_task(
            stopper.end(run_id, Error(code="interrupted", message="Stopped."))
        )
        await entered()
        # Same iteration, in order: the read result is delivered, the
        # timeout expires and cancels the run task, then the finalization
        # resumes before the run task does. The deadline stays in the
        # future so rescheduling arms a timer instead of firing inline.
        # Both timers share one deadline. The read result is armed first
        # and is the loop's earliest timer, so it is the heap's root when
        # the timeout is armed, and an equal deadline never displaces
        # the root: the read result runs first whatever the load. Were
        # the order ever to flip, the run would survive and this test
        # would fail with or without the fix; it cannot pass for the
        # wrong reason.
        now = loop.time() + 0.05
        loop.call_at(now, read_result.set_result, run)
        timeouts[0].reschedule(now)

        # On acb02989 the run survives and the stop stays waiting; say so
        # at once instead of hanging on the guard, then let it finish.
        survivor = asyncio.create_task(survived.wait())
        await asyncio.wait_for(
            asyncio.wait({stop, survivor}, return_when=asyncio.FIRST_COMPLETED),
            HANG_GUARD_SECONDS,
        )
        survivor.cancel()
        try:
            assert not survived.is_set(), "the inner timeout swallowed the stop"
            assert stop.done(), "the stop is still waiting for a surviving run"
        finally:
            release.set()
        assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
        assert task.cancelled()
        assert task.cancel_calls == 2
        assert advanced == [chat.id]
        stored = RunStore(settings.database_path).get_run(run_id)
        assert stored is not None and stored.status == "error"

    asyncio.run(scenario())


def test_a_terminal_write_that_commits_then_raises_still_reports_stopped(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The retry returns False for a run this stop itself ended.

    ``try_end_run`` commits and then raises; treating the retry's
    ``False`` as a natural finish reported ``finished`` and skipped the
    timed-out schedule streak (round 2 review). The terminal event's
    code tells the two apart.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = accept_chat_message(settings.database_path, chat.id, "first", "fixture", None, ())
        assert run_id is not None
        original = RunStore.try_end_run
        calls = 0

        def commit_then_raise(store: RunStore, ended_id: str, event: Error) -> bool:
            nonlocal calls
            calls += 1
            result = original(store, ended_id, event)
            if calls == 1:
                raise sqlite3.OperationalError("committed, then failed")
            return result

        monkeypatch.setattr(RunStore, "try_end_run", commit_then_raise)
        advanced: list[str] = []
        stopper = RunStopper(
            settings.database_path,
            lambda _run_id: None,
            lambda _task: False,
            lambda _run_id: None,
            advanced.append,
            _timed_out,
            lambda _run_id: None,
        )
        outcome = await stopper.end(run_id, Error(code="interrupted", message="Stopped."))
        assert outcome == "stopped"
        assert calls == 2
        assert advanced == [chat.id]

    asyncio.run(scenario())


def test_a_run_crash_recovery_ended_before_the_retry_reports_finished(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The retry's False can also be somebody else's terminal write.

    The first ``try_end_run`` raises before it commits; before the retry,
    crash recovery ends the run. It also writes ``interrupted``, with its
    own message. Comparing only the code reported ``stopped`` for a run
    this stop did not end (round 3 review); the whole event tells them
    apart.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        run_id = accept_chat_message(settings.database_path, chat.id, "first", "fixture", None, ())
        assert run_id is not None
        original = RunStore.try_end_run
        calls = 0

        def raise_then_lose(store: RunStore, ended_id: str, event: Error) -> bool:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise sqlite3.OperationalError("failed before the commit")
            recovered = Error(code="interrupted", message=INTERRUPTED_MESSAGE)
            assert original(store, ended_id, recovered)
            return original(store, ended_id, event)

        monkeypatch.setattr(RunStore, "try_end_run", raise_then_lose)
        advanced: list[str] = []
        stopper = RunStopper(
            settings.database_path,
            lambda _run_id: None,
            lambda _task: False,
            lambda _run_id: None,
            advanced.append,
            _timed_out,
            lambda _run_id: None,
        )
        outcome = await stopper.end(run_id, Error(code="interrupted", message="Stopped."))
        assert outcome == "finished"
        assert calls == 2
        assert advanced == []

    asyncio.run(scenario())
