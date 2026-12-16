"""Stop everything failure paths the post-merge review of #358 listed.

Task 587: a snapshot read that fails starts no queued message; ending
the held waiting messages touches only ``queued`` rows, a partial
failure still frees what it ended, and a held scheduled run frees its
concurrency place. Real SQLite, gates on events, no sleeps.
"""

import asyncio
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.api.run_limits import RunLimits
from maxd.providers.base import Error
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.chat_queue import accept_chat_message
from maxd.store.goals import ScheduleStore
from support.queue_errors import HeldTimers
from support.run_stop import HeldProvider, run_events, stop_launcher, stop_limits, stop_settings
from support.waits import HANG_GUARD_SECONDS


def _status(settings: Settings, run_id: str) -> str:
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    return run.status


def _accept(launcher: run_launch.RunLauncher, conversation_id: str, text: str) -> str:
    run_id = launcher.interactive(conversation_id, text, None, ())
    assert run_id is not None
    return run_id


class FailingEnds:
    """Both end writes raise a store error for the named runs."""

    def __init__(self, monkeypatch: MonkeyPatch) -> None:
        self.run_ids: set[str] = set()
        original = RunStore.try_end_run
        original_queued = RunStore.try_end_queued_run

        def failing(store: RunStore, run_id: str, event: Error) -> bool:
            if run_id in self.run_ids:
                raise sqlite3.OperationalError("disk I/O error")
            return original(store, run_id, event)

        def failing_queued(store: RunStore, run_id: str, event: Error) -> bool:
            if run_id in self.run_ids:
                raise sqlite3.OperationalError("disk I/O error")
            return original_queued(store, run_id, event)

        monkeypatch.setattr(RunStore, "try_end_run", failing)
        monkeypatch.setattr(RunStore, "try_end_queued_run", failing_queued)


def test_a_failed_snapshot_read_starts_no_queued_message(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 587: ``list_in_flight`` raises, so the resume in the
    ``finally`` must not advance every waiting chat with an empty held
    set; the error reaches the caller and a second Stop everything,
    once the store works, ends the same runs."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        conversations = ConversationStore(settings.database_path)
        x = conversations.create_conversation("x")
        y = conversations.create_conversation("y")
        original = RunStore.list_in_flight
        try:
            first = _accept(launcher, x.id, "first")
            second = _accept(launcher, x.id, "second")
            # A waiting message in an idle chat: a resume would start it.
            waiting = accept_chat_message(
                settings.database_path, y.id, "waiting", settings.provider, None, ()
            )
            assert waiting is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)

            def broken(_store: RunStore) -> list[Run]:
                raise sqlite3.OperationalError("database is locked")

            monkeypatch.setattr(RunStore, "list_in_flight", broken)
            with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                await launcher.stop_all()
            assert provider.prompts == ["first"]
            assert _status(settings, first) == "running"
            assert _status(settings, second) == "queued"
            assert _status(settings, waiting) == "queued"

            monkeypatch.setattr(RunStore, "list_in_flight", original)
            assert await launcher.stop_all() == [first, second, waiting]
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first"]
            for run_id in (first, second, waiting):
                assert run_events(settings, run_id) == [("error", "interrupted")]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_held_waiting_message_that_started_is_not_ended_by_the_advance(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 587 (a): ending held waiting messages matches only
    ``queued`` rows, so one that is running by the time the advance
    reaches it is left to its own stop path, with no terminal event
    written behind RunStopper's back."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        failing = FailingEnds(monkeypatch)
        try:
            first = _accept(launcher, chat.id, "first")
            second = _accept(launcher, chat.id, "second")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            failing.run_ids.update({first, second})
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            failing.run_ids.clear()
            # The held row was claimed before the next advance reached it.
            with sqlite3.connect(settings.database_path) as connection:
                connection.execute("UPDATE runs SET status = 'running' WHERE id = ?", (second,))
            later = _accept(launcher, chat.id, "later")
            assert _status(settings, second) == "running"
            assert run_events(settings, second) == []
            assert _status(settings, later) == "queued"
            assert provider.prompts == ["first"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_partial_held_end_failure_keeps_what_it_ended_and_retries_the_rest(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 587 (b): the first held end lands and the second fails, so
    the landed one stays ended, the failed one stays waiting ahead of
    the owner's new message, and the advance retry ends it."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        failing = FailingEnds(monkeypatch)
        try:
            first = _accept(launcher, chat.id, "first")
            second = _accept(launcher, chat.id, "second")
            third = _accept(launcher, chat.id, "third")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            failing.run_ids.update({first, second, third})
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            failing.run_ids.difference_update({first, second})
            later = _accept(launcher, chat.id, "later")
            assert _status(settings, second) == "error"
            assert run_events(settings, second) == [("error", "interrupted")]
            assert _status(settings, third) == "queued"
            assert _status(settings, later) == "queued"
            assert provider.prompts == ["first"]
            assert launcher.advances.retrying() == frozenset({chat.id})
            failing.run_ids.clear()
            timers.fire_all()
            assert _status(settings, third) == "error"
            assert run_events(settings, third) == [("error", "interrupted")]
            assert _status(settings, later) == "queued"
            assert await launcher.stop(first, reason="owner") == "stopped"
            await asyncio.wait_for(provider.completed("later").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "later"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_held_scheduled_run_frees_its_concurrency_place(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 587 (b): a scheduled run held waiting in its home chat
    keeps the one concurrency place until the advance ends it.
    Stop everything records the slot waiting behind it as skipped
    (task 421), so ending the held run is proved by a slot offered
    afterwards starting at once."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        limits = RunLimits(
            chat_seconds=60,
            scheduled_seconds=60,
            tidy_seconds=60,
            text_job_seconds=60,
            scheduled_concurrency=1,
            advance_retry_seconds=(3600.0, 3600.0, 3600.0),
        )
        launcher = stop_launcher(settings, provider, limits, None)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        schedules = ScheduleStore(settings.database_path)
        now = datetime.now(UTC)
        due = now + timedelta(minutes=5)
        held_schedule = schedules.create_from_chat(
            ScheduleSpec(
                prompt="scheduled held", kind="once", run_at=due, approval_mode="full_auto"
            ),
            now,
            chat.id,
        )
        next_schedule = schedules.create(
            ScheduleSpec(
                prompt="scheduled next", kind="once", run_at=due, approval_mode="full_auto"
            ),
            now,
        )
        failing = FailingEnds(monkeypatch)
        try:
            first = _accept(launcher, chat.id, "first")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            launcher.scheduled(DueSlot(held_schedule, due))
            held_run = next(
                run
                for run in RunStore(settings.database_path).list_in_flight()
                if run.schedule_id == held_schedule.id
            )
            assert held_run.status == "queued"
            # The one scheduled place is the held run's, so this waits.
            launcher.scheduled(DueSlot(next_schedule, due))
            failing.run_ids.update({first, held_run.id})
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            assert _status(settings, held_run.id) == "queued"
            assert provider.prompts == ["first"]
            # Stop everything skipped the waiting slot: it is consumed
            # and never runs (task 421, M24 part 2).
            next_after = schedules.get(next_schedule.id)
            assert next_after is not None and next_after.last_slot == due
            failing.run_ids.clear()
            later = _accept(launcher, chat.id, "later")
            # The advance ends the held run, freeing its place; a slot
            # offered now starts at once instead of waiting.
            for _ in range(100):
                if _status(settings, held_run.id) == "error":
                    break
                await asyncio.sleep(0.05)
            assert _status(settings, held_run.id) == "error"
            assert run_events(settings, held_run.id) == [("error", "interrupted")]
            assert _status(settings, later) == "queued"
            after_schedule = schedules.create(
                ScheduleSpec(
                    prompt="scheduled after", kind="once", run_at=due, approval_mode="full_auto"
                ),
                now,
            )
            launcher.scheduled(DueSlot(after_schedule, due))
            await asyncio.wait_for(provider.completed("scheduled after").wait(), HANG_GUARD_SECONDS)
            assert await launcher.stop(first, reason="owner") == "stopped"
            await asyncio.wait_for(provider.completed("later").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "scheduled after", "later"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
