"""Shutdown never returns with a run task still running (task 349).

Round 3 review: ``RunLauncher.close()`` leaves a run that is being
finalized to its finalization. A finalization that finds the run already
finished returns without touching the run task, so shutdown has to take
that task itself before it moves on. The interleaving is held on events,
not sleeps. A stop joining that wait keeps its own ending even when
the run task crashes on its way out (task 510).
"""

import asyncio
import logging
import threading
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_execute
from maxd.api.run_tabs import RunTabCloser
from maxd.approvals.broker import ApprovalBroker
from maxd.providers.base import Done, Error
from maxd.run_error_detail import STOPPED_MESSAGE
from maxd.store import ConversationStore, Run, RunStore
from support.run_stop import (
    GetRunGate,
    HeldProvider,
    HeldPush,
    entered,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
)
from support.waits import HANG_GUARD_SECONDS


def test_close_waits_for_a_finished_run_its_stop_did_not_touch(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """The reply is committed and the run task is still in its last steps.

    A stop arrives, reads the run as finished and reports ``finished``
    without cancelling or awaiting the task. ``close()`` had skipped that
    task because its run was being finalized, saw no finalization left and
    went on to close the tabs with the task still running. It must wait
    for the task, so the bookkeeping and the push it still owes happen
    before the engine closes what they use.
    """

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        push = HeldPush()
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), push)
        record_started = threading.Event()
        record_release = threading.Event()
        original_record = run_execute.record_schedule_outcome

        def held_record(
            database_path: Path, record: Run, event: Done | Error, desktop_failure: bool
        ) -> int | None:
            record_started.set()
            record_release.wait(HANG_GUARD_SECONDS)
            return original_record(database_path, record, event, desktop_failure)

        monkeypatch.setattr(run_execute, "record_schedule_outcome", held_record)
        close: asyncio.Task[None] | None = None
        reads: GetRunGate | None = None
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            run_task = next(iter(launcher.tasks))
            provider.release("first")
            # The reply is committed; the task is held in the step after it.
            assert await asyncio.to_thread(record_started.wait, HANG_GUARD_SECONDS)

            drained: list[bool] = []
            original_drain = RunTabCloser.drain

            async def recording_drain(closer: RunTabCloser) -> None:
                # close() drains the tabs right after its run-task loop.
                drained.append(run_task.done())
                await original_drain(closer)

            monkeypatch.setattr(RunTabCloser, "drain", recording_drain)
            reads = GetRunGate(monkeypatch, True)
            stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
            # The finalization has read the finished run and is held, so
            # the run counts as being finalized when close() takes its list.
            assert await asyncio.to_thread(reads.entered.wait, HANG_GUARD_SECONDS)
            close = asyncio.create_task(launcher.close())
            await entered()
            reads.release.set()
            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "finished"

            # Either close() moved on to the tabs (the defect) or it took
            # the run task itself; wait for whichever happens.
            async def settled() -> None:
                while not drained and run_task.cancelling() == 0:
                    await entered()

            await asyncio.wait_for(settled(), HANG_GUARD_SECONDS)
            assert drained == [], "close() moved on while the run task was still running"
            assert not close.done()
            record_release.set()

            await asyncio.wait_for(close, HANG_GUARD_SECONDS)
            assert drained == [True]
            assert push.calls == [run_id]
            assert run_events(settings, run_id) == [("text_delta", None), ("done", None)]
        finally:
            record_release.set()
            if reads is not None:
                reads.release.set()
            provider.release_all()
            if close is None:
                await launcher.close()
            else:
                await asyncio.wait_for(close, HANG_GUARD_SECONDS)

    asyncio.run(scenario())


def test_a_stop_joining_shutdown_keeps_its_ending_when_cleanup_crashes(
    tmp_path: Path, monkeypatch: MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Both endings are in flight: shutdown cancelled the task first,
    then the owner's stop registered its finalization. The crash in
    cleanup must not write the shutdown ``interrupted`` ending over
    the stop's, because the finalization writes after the callback
    (task 510)."""
    caplog.set_level(logging.INFO)

    def broken_end_run(_broker: ApprovalBroker, _run_id: str) -> None:
        raise RuntimeError("broker cleanup failed")

    monkeypatch.setattr(ApprovalBroker, "end_run", broken_end_run)

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, True)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        close: asyncio.Task[None] | None = None
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "first", None, ())
            assert run_id is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            close = asyncio.create_task(launcher.close())
            # Shutdown cancelled the task; its cleanup is held open.
            await asyncio.wait_for(provider.cancelled.wait(), HANG_GUARD_SECONDS)
            await entered()
            stop = asyncio.create_task(launcher.stop(run_id, reason="owner"))
            await entered()
            provider.cancel_release.set()

            assert await asyncio.wait_for(stop, HANG_GUARD_SECONDS) == "stopped"
            await asyncio.wait_for(close, HANG_GUARD_SECONDS)
            terminal = RunStore(settings.database_path).terminal_error(run_id)
            assert terminal is not None
            assert (terminal.code, terminal.message) == ("interrupted", STOPPED_MESSAGE)
            assert run_events(settings, run_id) == [("error", "interrupted")]
        finally:
            provider.release_all()
            if close is None:
                await launcher.close()
            else:
                await asyncio.wait_for(close, HANG_GUARD_SECONDS)

    asyncio.run(scenario())
    assert [r.getMessage() for r in caplog.records].count("run_task_failed") == 1
