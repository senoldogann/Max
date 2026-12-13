"""Chat queue leftovers a transient store error must not strand.

Task 471: ending a claimed run whose start failed is retried, and a
``waiting_chats`` error in a queue resume neither skips the scheduled
drain nor loses the chat part. Round 2 pins the neighbours the review
mutated: a held chat's end retry still ends its row without advancing
it, a resume retry keeps every held chat, a successful resume drops
the pending retry, and close cancels end retries. Real SQLite; retry
timers are held and fired by the test where the order matters.
"""

import asyncio
import logging
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.api.chat_advance import ChatAdvances
from maxd.api.run_limits import RunLimits
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.chat_queue import accept_chat_message
from maxd.store.goals import ScheduleStore
from support.queue_errors import (
    FailingEnd,
    FlakyInterrupt,
    FlakyWaiting,
    HeldTimers,
    LogEvent,
    break_first_history_read,
)
from support.run_stop import HeldProvider, run_events, stop_launcher, stop_settings
from support.waits import HANG_GUARD_SECONDS


def _limits(retries: tuple[float, ...], scheduled_concurrency: int) -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=scheduled_concurrency,
        advance_retry_seconds=retries,
    )


def _status(settings: Settings, run_id: str) -> str:
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    return run.status


def _queued(settings: Settings, conversation_id: str, text: str) -> str:
    run_id = accept_chat_message(
        settings.database_path, conversation_id, text, settings.provider, None
    )
    assert run_id is not None
    return run_id


def test_a_failed_start_whose_end_write_fails_is_ended_by_a_retry(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 item 1: the end write is retried, so the chat is not stuck."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        first = _queued(settings, chat.id, "first")
        second = _queued(settings, chat.id, "second")
        launcher = stop_launcher(settings, provider, _limits((0.0, 0.0, 0.0), 2), None)
        break_first_history_read(monkeypatch)
        interrupt = FlakyInterrupt(monkeypatch, first, failures=2)
        try:
            launcher.resume_queue()
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert interrupt.calls == 3
            assert _status(settings, first) == "error"
            assert run_events(settings, first) == [("error", "interrupted")]
            assert run_events(settings, second)[-1] == ("done", None)
            assert provider.prompts == ["second"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_failed_start_that_cannot_be_ended_is_logged_once_with_its_run_id(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 item 1: the bounded schedule gives up with one error log."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        first = _queued(settings, chat.id, "first")
        second = _queued(settings, chat.id, "second")
        launcher = stop_launcher(settings, provider, _limits((0.0, 0.0), 2), None)
        break_first_history_read(monkeypatch)
        interrupt = FlakyInterrupt(monkeypatch, first, failures=99)
        failed = LogEvent("chat_failed_start_end_failed")
        logger = logging.getLogger("maxd.api.chat_advance")
        logger.addHandler(failed)
        try:
            launcher.resume_queue()
            await asyncio.wait_for(failed.seen.wait(), HANG_GUARD_SECONDS)
            # The first write plus both retries of the bounded schedule.
            assert interrupt.calls == 3
            assert len(failed.records) == 1
            assert failed.records[0].__dict__["run_id"] == first
            assert _status(settings, first) == "running"
            assert _status(settings, second) == "queued"
            assert provider.prompts == []
        finally:
            logger.removeHandler(failed)
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_waiting_chats_error_in_stop_all_still_drains_before_the_retry(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 item 2: the drain runs whatever the chat part did."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"scheduled one"}, False, False)
        launcher = stop_launcher(settings, provider, _limits((3600.0, 3600.0), 1), None)
        timers = HeldTimers(monkeypatch)
        now = datetime.now(UTC)
        due = now + timedelta(minutes=5)
        schedules = ScheduleStore(settings.database_path)
        one = schedules.create(
            ScheduleSpec(
                prompt="scheduled one", kind="once", run_at=due, approval_mode="full_auto"
            ),
            now,
        )
        two = schedules.create(
            ScheduleSpec(
                prompt="scheduled two", kind="once", run_at=due, approval_mode="full_auto"
            ),
            now,
        )
        try:
            launcher.scheduled(DueSlot(one, due))
            await asyncio.wait_for(provider.started("scheduled one").wait(), HANG_GUARD_SECONDS)
            # The one scheduled place is taken, so this slot waits its turn.
            launcher.scheduled(DueSlot(two, due))
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            queued = _queued(settings, chat.id, "queued")
            waiting = FlakyWaiting(monkeypatch, frozenset({1}))
            in_flight = [run.id for run in RunStore(settings.database_path).list_in_flight()]
            # Stop everything ends the scheduled run while the queue is
            # paused, so only its resume can drain the waiting slot; the
            # waiting-chats read of that resume fails once.
            stopped = await launcher.stop_all()
            assert stopped == in_flight
            assert waiting.calls == 1
            # The drain already launched the waiting slot, before the
            # resume retry is fired: its run row exists and it finishes.
            launched = [run.id for run in RunStore(settings.database_path).list_in_flight()]
            assert len(launched) == 1 and launched[0] not in in_flight
            await asyncio.wait_for(provider.completed("scheduled two").wait(), HANG_GUARD_SECONDS)
            timers.fire_all()
            assert waiting.calls == 2
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert run_events(settings, queued) == [("error", "interrupted")]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_waiting_chats_error_in_a_plain_resume_is_retried(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 item 2: the chat part waits for the retry, then starts."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits((3600.0, 3600.0), 2), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        queued = _queued(settings, chat.id, "queued")
        waiting = FlakyWaiting(monkeypatch, frozenset({1}))
        try:
            launcher.resume_queue()
            assert waiting.calls == 1
            assert _status(settings, queued) == "queued"
            assert provider.prompts == []
            timers.fire_all()
            await asyncio.wait_for(provider.completed("queued").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert waiting.calls == 2
            assert run_events(settings, queued)[-1] == ("done", None)
            assert provider.prompts == ["queued"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_held_chats_end_retry_ends_the_row_without_advancing_it(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 round 2, finding 1: stop everything holding a chat whose
    failed start's end write is retrying must not cancel that retry (the
    row would stay ``running`` taskless and no next message could start
    anything), and the retry ending the row must not advance the held
    chat. The owner's next message then starts the oldest waiting one."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits((3600.0, 3600.0), 2), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        first = _queued(settings, chat.id, "first")
        second = _queued(settings, chat.id, "second")
        break_first_history_read(monkeypatch)
        interrupt = FlakyInterrupt(monkeypatch, first, failures=2)
        failing_end = FailingEnd(monkeypatch)
        try:
            launcher.resume_queue()
            assert _status(settings, first) == "running"
            assert _status(settings, second) == "queued"
            assert len(timers.timers) == 1
            failing_end.run_ids.update({first, second})
            with pytest.raises(run_launch.StopAllIncomplete) as raised:
                await launcher.stop_all()
            assert sorted(raised.value.run_ids) == sorted([first, second])
            # The store recovers for stop everything, but the held end
            # retry fails once more and reschedules: the hold survives
            # the reschedule, so the row is still running and nothing
            # started (task 471 round 3, R5).
            failing_end.run_ids.clear()
            timers.fire_all()
            assert interrupt.calls == 2
            assert _status(settings, first) == "running"
            assert _status(settings, second) == "queued"
            assert provider.prompts == []
            timers.fire_all()
            assert interrupt.calls == 3
            assert _status(settings, first) == "error"
            assert run_events(settings, first) == [("error", "interrupted")]
            # Held: the waiting message did not start by itself.
            assert _status(settings, second) == "queued"
            assert provider.prompts == []
            third = launcher.interactive(chat.id, "third", None)
            assert third is not None
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.completed("third").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["second", "third"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_resume_retry_still_holds_the_chat_stop_all_could_not_stop(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 round 2: the held set survives into the resume retry."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits((3600.0, 3600.0), 2), None)
        timers = HeldTimers(monkeypatch)
        conversations = ConversationStore(settings.database_path)
        held_chat = conversations.create_conversation("held")
        other_chat = conversations.create_conversation("other")
        held = _queued(settings, held_chat.id, "held waiting")
        waiting = FlakyWaiting(monkeypatch, frozenset({1}))
        failing_end = FailingEnd(monkeypatch)
        failing_end.run_ids.add(held)
        try:
            with pytest.raises(run_launch.StopAllIncomplete) as raised:
                await launcher.stop_all()
            assert raised.value.run_ids == (held,)
            assert waiting.calls == 1
            failing_end.run_ids.clear()
            other = _queued(settings, other_chat.id, "other waiting")
            timers.fire_all()
            await asyncio.wait_for(provider.completed("other waiting").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert waiting.calls == 2
            assert _status(settings, held) == "queued"
            assert _status(settings, other) == "done"
            assert provider.prompts == ["other waiting"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_resume_retry_keeps_every_held_chat(monkeypatch: MonkeyPatch) -> None:
    """Task 471 round 2: a chat held by an earlier resume failure or by
    ``cancel`` stays held when a later resume failure replaces the retry."""

    async def scenario() -> None:
        timers = HeldTimers(monkeypatch)
        resumed: list[tuple[frozenset[str], int]] = []
        advances = ChatAdvances(lambda _chat: None, (3600.0, 3600.0), lambda _run: None)
        error = sqlite3.OperationalError("database is locked")

        def resume(held: frozenset[str], attempt: int) -> None:
            resumed.append((held, attempt))

        advances.resume_failed(frozenset({"x"}), resume, 1, error)
        advances.cancel("y")
        advances.resume_failed(frozenset({"z"}), resume, 1, error)
        timers.fire_all()
        assert resumed == [(frozenset({"x", "y", "z"}), 2)]
        # That retry has fired, so a later failure's held set is its
        # own: the old chats are not carried into it (round 3, R3).
        advances.resume_failed(frozenset({"w"}), resume, 1, error)
        timers.fire_all()
        assert resumed[-1] == (frozenset({"w"}), 2)

    asyncio.run(scenario())


def test_a_successful_resume_drops_the_pending_resume_retry(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 round 2: no second resume runs from the dropped retry."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits((3600.0, 3600.0), 2), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        queued = _queued(settings, chat.id, "queued")
        waiting = FlakyWaiting(monkeypatch, frozenset({1}))
        try:
            launcher.resume_queue()
            assert waiting.calls == 1
            launcher.resume_queue()
            await asyncio.wait_for(provider.completed("queued").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            timers.fire_all()
            assert waiting.calls == 2
            assert provider.prompts == ["queued"]
            assert _status(settings, queued) == "done"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_close_cancels_a_pending_end_retry(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    """Task 471 round 2: shutdown starts no end retry after close."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits((3600.0, 3600.0), 2), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        first = _queued(settings, chat.id, "first")
        second = _queued(settings, chat.id, "second")
        break_first_history_read(monkeypatch)
        interrupt = FlakyInterrupt(monkeypatch, first, failures=1)
        try:
            launcher.resume_queue()
            assert _status(settings, first) == "running"
            assert len(timers.timers) == 1
            await launcher.close()
            timers.fire_all()
            assert interrupt.calls == 1
            assert _status(settings, first) == "running"
            assert _status(settings, second) == "queued"
            assert provider.prompts == []
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
