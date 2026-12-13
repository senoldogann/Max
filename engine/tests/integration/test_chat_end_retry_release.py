"""Task 471, the held end retry: stop everything holding a chat whose
failed start's end write is still retrying keeps that retry, the retry
ends the row without advancing the held chat, and the owner's message
un-holds that chat, and only that chat. The advance that scheduled a
retry does not claim again against the store that just failed, and
another run's stale entry does not strand the waiting messages.
Real SQLite; retry timers are held and fired by the test.
"""

import asyncio
import sqlite3
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.api.run_limits import RunLimits
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.chat_queue import accept_chat_message
from support.queue_errors import (
    BrokenHistoryReads,
    FailingEnd,
    FlakyInterrupt,
    HeldTimers,
    break_first_history_read,
)
from support.run_stop import HeldProvider, run_events, stop_launcher, stop_settings
from support.waits import HANG_GUARD_SECONDS


def _limits() -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
        advance_retry_seconds=(3600.0, 3600.0),
    )


def _status(settings: Settings, run_id: str) -> str:
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    return run.status


def _queued(settings: Settings, conversation_id: str, text: str) -> str:
    run_id = accept_chat_message(
        settings.database_path, conversation_id, text, settings.provider, None, ()
    )
    assert run_id is not None
    return run_id


def test_an_owner_message_before_the_held_end_retry_fires_un_holds_the_chat(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 round 3, finding 1 (the re-check's probe A): the owner
    sends another message while the held end retry is still pending;
    when the retry ends the row it advances, oldest waiting first."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits(), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        first = _queued(settings, chat.id, "first")
        second = _queued(settings, chat.id, "second")
        break_first_history_read(monkeypatch)
        interrupt = FlakyInterrupt(monkeypatch, first, failures=1)
        failing_end = FailingEnd(monkeypatch)
        try:
            launcher.resume_queue()
            assert _status(settings, first) == "running"
            assert len(timers.timers) == 1
            failing_end.run_ids.update({first, second})
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            failing_end.run_ids.clear()
            # The owner sends before the held retry timer fires: the
            # message queues behind the still-running row for now.
            third = launcher.interactive(chat.id, "third", None, ())
            assert third is not None
            assert _status(settings, second) == "queued"
            assert _status(settings, third) == "queued"
            assert provider.prompts == []
            timers.fire_all()
            assert interrupt.calls == 2
            assert _status(settings, first) == "error"
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.completed("third").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["second", "third"]
            assert _status(settings, second) == "done"
            assert _status(settings, third) == "done"
            assert run_events(settings, first) == [("error", "interrupted")]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_pending_end_retry_stops_the_advance_claiming_again(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 round 3, finding 2 (the re-check's probe B): a claimed
    start fails, its end write is locked and retrying, and the owner's
    POST returns normally instead of claiming again against the store
    that just failed."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits(), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        break_first_history_read(monkeypatch)
        claims = 0
        original_claim = run_launch.claim_next_chat_message

        def counting_claim(path: Path, conversation_id: str) -> Run | None:
            nonlocal claims
            claims += 1
            if claims > 1:
                raise sqlite3.OperationalError("database is locked")
            return original_claim(path, conversation_id)

        monkeypatch.setattr(run_launch, "claim_next_chat_message", counting_claim)

        def locked_end(store: RunStore, run_id: str, message: str) -> bool:
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(RunStore, "try_interrupt_run", locked_end)
        try:
            # Returns normally: the message is durable and its failed
            # start's end write is retrying behind the held timer.
            first = launcher.interactive(chat.id, "first", None, ())
            assert first is not None
            assert claims == 1
            assert _status(settings, first) == "running"
            assert len(timers.timers) == 1
            assert provider.prompts == []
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
        launcher = stop_launcher(settings, provider, _limits(), None)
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
            third = launcher.interactive(chat.id, "third", None, ())
            assert third is not None
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.completed("third").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["second", "third"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_another_runs_stale_end_retry_does_not_strand_the_waiting_messages(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 round 4, finding 1 (re-check 3's probe P1): a held end
    retry belongs to ``first``; the owner stops ``first`` by hand, the
    advance claims ``second``, whose start fails with an end write that
    lands, and ``third`` must start instead of sitting queued behind
    ``first``'s stale entry with no timer left."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits(), None)
        timers = HeldTimers(monkeypatch)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        first = _queued(settings, chat.id, "first")
        second = _queued(settings, chat.id, "second")
        third = _queued(settings, chat.id, "third")
        break_first_history_read(monkeypatch)
        interrupt = FlakyInterrupt(monkeypatch, first, failures=1)
        failing_end = FailingEnd(monkeypatch)
        try:
            launcher.resume_queue()
            assert _status(settings, first) == "running"
            assert len(timers.timers) == 1
            failing_end.run_ids.update({first, second, third})
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            failing_end.run_ids.clear()
            # The store recovers and the owner stops first by hand before
            # its held retry fires. The hand stop's advance claims second,
            # whose start fails reading its history and whose end write
            # lands at once, so the advance must go on to third.
            break_first_history_read(monkeypatch)
            outcome = await launcher.stop(first)
            assert outcome == "stopped"
            assert _status(settings, first) == "error"
            assert _status(settings, second) == "error"
            assert _status(settings, third) == "running"
            # First's stale retry fires, ends nothing and advances
            # nothing: third is already on its way. Only that timer
            # fires; third's watchdog is held too and stays held.
            timers.fire_next()
            assert interrupt.calls == 2
            await asyncio.wait_for(provider.completed("third").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["third"]
            assert _status(settings, third) == "done"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_an_owner_message_un_holds_only_its_own_chat(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Task 471 round 4, finding 2 (re-check 3's probe P3): two held
    chats have end retries pending and the owner writes to one; the
    other chat's waiting message stays queued and never reaches the
    provider, because stop everything tried to stop it."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits(), None)
        timers = HeldTimers(monkeypatch)
        conversations = ConversationStore(settings.database_path)
        a = conversations.create_conversation("a")
        b = conversations.create_conversation("b")
        a1 = _queued(settings, a.id, "a1")
        a2 = _queued(settings, a.id, "a2")
        b1 = _queued(settings, b.id, "b1")
        b2 = _queued(settings, b.id, "b2")
        history = BrokenHistoryReads(monkeypatch, failures=2)
        interrupt_a = FlakyInterrupt(monkeypatch, a1, failures=1)
        interrupt_b = FlakyInterrupt(monkeypatch, b1, failures=1)
        failing_end = FailingEnd(monkeypatch)
        try:
            launcher.resume_queue()
            assert history.calls == 2
            assert _status(settings, a1) == "running"
            assert _status(settings, b1) == "running"
            assert len(timers.timers) == 2
            failing_end.run_ids.update({a1, a2, b1, b2})
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            failing_end.run_ids.clear()
            # The owner writes to a only, inside both retry windows.
            a3 = launcher.interactive(a.id, "a3", None, ())
            assert a3 is not None
            timers.fire_all()
            assert interrupt_a.calls == 2
            assert interrupt_b.calls == 2
            assert _status(settings, a1) == "error"
            assert _status(settings, b1) == "error"
            # B is still held: its waiting message did not start.
            assert _status(settings, b2) == "queued"
            await asyncio.wait_for(provider.completed("a3").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["a2", "a3"]
            assert "b2" not in provider.prompts
            assert _status(settings, a2) == "done"
            assert _status(settings, a3) == "done"
            assert _status(settings, b2) == "queued"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
