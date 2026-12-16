"""Queue ownership regressions from the task 721 follow-up review."""

import asyncio
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.api.run_stop import RunStopper
from maxd.api.run_watchdogs import StopOutcome
from maxd.api.scheduled_queue import ScheduledQueue
from maxd.providers.base import Error
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import ConversationStore, Run, RunStore, connect
from maxd.store.chat_queue import accept_chat_message
from maxd.store.chat_queue import claim_next_chat_message as claim
from maxd.store.goals import ScheduleStore
from support.run_lifecycle import DUE, NOW, wait_finished
from support.run_resume import wait_idle
from support.run_stop import (
    HeldProvider,
    TryEndGate,
    entered,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
)
from support.waits import HANG_GUARD_SECONDS


def test_manual_resume_retries_the_claim_after_its_row_commits(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 721 finding 3: a write conflict stranded the once-only manual resume."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        db = settings.database_path
        chat = ConversationStore(db).create_conversation("Interrupted chat")
        original = accept_chat_message(db, chat.id, "Try again", settings.provider, None)
        assert original is not None
        started = claim(db, chat.id)
        assert started is not None and started.id == original
        runs = RunStore(db)
        assert runs.try_interrupt_run(original, INTERRUPTED_MESSAGE)

        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        errors = _busy_first_claim(monkeypatch)
        try:
            outcome, resumed = launcher.resume_run(original)
            assert outcome == "created" and resumed is not None
            assert len(errors) == 1
            queued = runs.get_run(resumed)
            assert queued is not None and queued.status == "queued"
            assert launcher.advances.retrying() == {chat.id}

            # No new dispatch or Resume call is needed to run the durable row.
            assert (await wait_finished(settings, resumed)).status == "done"
            await wait_idle(launcher)
            assert provider.prompts == ["Try again"]
            assert launcher.resume_run(original) == ("not_resumable", None)
            assert {run.id for run in runs.list_runs(chat.id)} == {original, resumed}
        finally:
            await launcher.close()

    asyncio.run(scenario())


def _busy_first_claim(monkeypatch: MonkeyPatch) -> list[sqlite3.OperationalError]:
    errors: list[sqlite3.OperationalError] = []

    def no_wait(path: Path) -> sqlite3.Connection:
        connection = connect(path)
        connection.execute("PRAGMA busy_timeout = 0")
        return connection

    def gated(
        path: Path, chat: str, *, include_scheduled: bool, reserved_schedules: tuple[str, ...]
    ) -> Run | None:
        if errors:
            return claim(
                path,
                chat,
                include_scheduled=include_scheduled,
                reserved_schedules=reserved_schedules,
            )
        with closing(connect(path)) as writer, writer, monkeypatch.context() as claim_scope:
            writer.execute("BEGIN IMMEDIATE")
            claim_scope.setattr("maxd.store.chat_queue.connect", no_wait)
            try:
                return claim(
                    path,
                    chat,
                    include_scheduled=include_scheduled,
                    reserved_schedules=reserved_schedules,
                )
            except sqlite3.OperationalError as error:
                assert "locked" in str(error)
                errors.append(error)
                raise

    monkeypatch.setattr(run_launch, "claim_next_chat_message", gated)
    return errors


@pytest.mark.parametrize("terminal_fails", [False, True])
def test_disconnected_schedule_stop_releases_only_after_its_terminal_commit(
    tmp_path: Path, monkeypatch: MonkeyPatch, terminal_fails: bool
) -> None:
    """Task 721 finding 4: a cancelled Stop caller stranded a reserved slot."""

    asyncio.run(_disconnect_before_commit(tmp_path, monkeypatch, terminal_fails))


async def _disconnect_before_commit(
    tmp_path: Path, monkeypatch: MonkeyPatch, terminal_fails: bool
) -> None:
    settings = stop_settings(tmp_path)
    db = settings.database_path
    schedules = ScheduleStore(db)
    runs = RunStore(db)
    chat = ConversationStore(db).create_conversation("Busy home")
    blocked = schedules.create_from_chat(
        ScheduleSpec(prompt="Never start", kind="once", run_at=DUE), NOW, chat.id
    )
    next_due = schedules.create(ScheduleSpec(prompt="Next", kind="once", run_at=DUE), NOW)
    home = next_due.conversation_id
    assert home is not None
    provider = HeldProvider({"Owner", "Next"}, False, False)
    limits = replace(stop_limits(60, 60), scheduled_concurrency=1)
    stoppers, released = _observe_stop(monkeypatch)
    launcher = stop_launcher(settings, provider, limits, None)
    requests: list[asyncio.Task[StopOutcome]] = []
    gate: TryEndGate | None = None
    try:
        assert launcher.interactive(chat.id, "Owner", None) is not None
        await asyncio.wait_for(provider.started("Owner").wait(), HANG_GUARD_SECONDS)
        launcher.scheduled(DueSlot(blocked, DUE))
        [queued] = [run for run in runs.list_runs(chat.id) if run.schedule_id == blocked.id]
        assert queued.status == "queued" and not launcher.is_active(queued.id)
        launcher.scheduled(DueSlot(next_due, DUE))
        assert runs.list_runs(home) == []
        gate = TryEndGate(monkeypatch, queued.id, 2 if terminal_fails else 0)
        requests.append(asyncio.create_task(launcher.stop(queued.id, reason="owner")))
        await gate.wait_entered()
        requests.append(asyncio.create_task(launcher.stop(queued.id, reason="owner")))
        await entered()
        assert len(stoppers) == 2 and stoppers[0] is stoppers[1]
        [finalization] = stoppers[0].active()
        await _disconnect(requests)
        assert not finalization.done() and not released and not runs.list_runs(home)
        gate.release.set()
        within_guard = asyncio.wait_for(asyncio.shield(finalization), HANG_GUARD_SECONDS)
        if terminal_fails:
            with pytest.raises(sqlite3.OperationalError, match="terminal write failed"):
                await within_guard
            still_queued = runs.get_run(queued.id)
            assert still_queued is not None and still_queued.status == "queued"
            assert not released and not runs.list_runs(home)
        else:
            assert await within_guard == "stopped"
            assert run_events(settings, queued.id) == [("error", "interrupted")]
            assert released.count(queued.id) == 1, "the terminal owner did not free the slot"
            [other] = runs.list_runs(home)
            assert other.status == "running"
            await asyncio.wait_for(provider.started("Next").wait(), HANG_GUARD_SECONDS)
            assert provider.prompts == ["Owner", "Next"]
    finally:
        if gate is not None:
            gate.release.set()
        provider.release_all()
        await launcher.close()
        await asyncio.gather(*requests, return_exceptions=True)


async def _disconnect(requests: list[asyncio.Task[StopOutcome]]) -> None:
    for request in requests:
        request.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request


@pytest.mark.parametrize("stop_all", [False, True])
def test_stopping_a_live_schedule_releases_its_place_once(
    tmp_path: Path, monkeypatch: MonkeyPatch, stop_all: bool
) -> None:
    """Task 721 finding 4: a live run's done callback already owns the place."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        schedules = ScheduleStore(settings.database_path)
        live = schedules.create(ScheduleSpec(prompt="Live", kind="once", run_at=DUE), NOW)
        home = live.conversation_id
        assert home is not None
        provider = HeldProvider({"Live"}, False, False)
        _, released = _observe_stop(monkeypatch)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            launcher.scheduled(DueSlot(live, DUE))
            await asyncio.wait_for(provider.started("Live").wait(), HANG_GUARD_SECONDS)
            [running] = RunStore(settings.database_path).list_runs(home)
            if stop_all:
                assert await launcher.stop_all() == [running.id]
            else:
                assert await launcher.stop(running.id, reason="owner") == "stopped"
            assert released == [running.id], "Stop released the running task's place twice"
            assert run_events(settings, running.id) == [("error", "interrupted")]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def _observe_stop(monkeypatch: MonkeyPatch) -> tuple[list[RunStopper], list[str]]:
    stoppers: list[RunStopper] = []
    released: list[str] = []
    end = RunStopper.end
    free = ScheduledQueue.ended

    async def observe_end(stopper: RunStopper, run_id: str, event: Error) -> StopOutcome:
        stoppers.append(stopper)
        return await end(stopper, run_id, event)

    def observe_release(queue: ScheduledQueue, run_id: str) -> None:
        released.append(run_id)
        free(queue, run_id)

    monkeypatch.setattr(RunStopper, "end", observe_end)
    monkeypatch.setattr(ScheduledQueue, "ended", observe_release)
    return stoppers, released
