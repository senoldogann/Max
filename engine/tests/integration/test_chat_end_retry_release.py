"""Task 471 round 3: the owner's message un-holds a chat whose failed
start's end write is still retrying, and the advance that scheduled
that retry does not claim again against the store that just failed.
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
from support.queue_errors import FailingEnd, FlakyInterrupt, HeldTimers, break_first_history_read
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
        settings.database_path, conversation_id, text, settings.provider, None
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
            third = launcher.interactive(chat.id, "third", None)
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
            first = launcher.interactive(chat.id, "first", None)
            assert first is not None
            assert claims == 1
            assert _status(settings, first) == "running"
            assert len(timers.timers) == 1
            assert provider.prompts == []
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
