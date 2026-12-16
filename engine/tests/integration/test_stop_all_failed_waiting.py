"""Task 473 item 1, decision D: a chat whose run cannot be stopped.

Stop everything still ends that chat's waiting messages from the
snapshot, the failed run stays visible and the request fails, a
message sent afterwards is new work behind that run, and only a
double failure (the waiting ends fail too) leaves the chat held.
A waiting message from that snapshot never starts afterwards: the
owner's next message, a hand stop's advance and the end retry each
end it instead, and a failed end write is retried. Real SQLite,
gates on events.
"""

import asyncio
import sqlite3
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.providers.base import Error
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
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


def test_a_failed_stop_still_ends_the_waiting_messages(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Decision D (a): the running run's stop fails, its two waiting
    messages are ended like any Stop everything ended them, neither
    starts, and the run stays active."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        failing = FailingEnds(monkeypatch)
        try:
            first = _accept(launcher, chat.id, "first")
            second = _accept(launcher, chat.id, "second")
            third = _accept(launcher, chat.id, "third")
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            failing.run_ids.add(first)
            with pytest.raises(run_launch.StopAllIncomplete) as raised:
                await launcher.stop_all()
            assert raised.value.run_ids == (first,)
            assert _status(settings, first) == "running"
            for run_id in (second, third):
                assert _status(settings, run_id) == "error"
                assert run_events(settings, run_id) == [("error", "interrupted")]
            assert provider.prompts == ["first"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_message_after_a_failed_stop_waits_for_that_run(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Decision D (b): a message sent after the failed Stop everything
    is new work; it waits behind the run that could not be stopped
    and starts when that run ends, without the ended waiting
    messages ever starting."""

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
            failing.run_ids.add(first)
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            failing.run_ids.clear()
            later = _accept(launcher, chat.id, "later")
            assert _status(settings, later) == "queued"
            assert provider.prompts == ["first"]
            # The owner stops the failed run by hand; only the new
            # message starts.
            assert await launcher.stop(first, reason="owner") == "stopped"
            await asyncio.wait_for(provider.completed("later").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "later"]
            assert _status(settings, second) == "error"
            assert _status(settings, later) == "done"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_double_failure_holds_the_chat_until_the_next_stop_all(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Decision D (c): ending the waiting messages fails too, so they
    stay waiting and none starts by itself; a second Stop everything
    once the store works ends them and the failed run."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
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
            assert _status(settings, first) == "running"
            assert _status(settings, second) == "queued"
            assert _status(settings, third) == "queued"
            assert provider.prompts == ["first"]
            failing.run_ids.clear()
            assert await launcher.stop_all() == [first, second, third]
            for run_id in (first, second, third):
                assert _status(settings, run_id) == "error"
                assert run_events(settings, run_id) == [("error", "interrupted")]
            assert provider.prompts == ["first"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_after_a_double_failure_an_owner_message_ends_the_held_waiting(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Decision D clarification: after a double failure the owner's
    next message ends the snapshot's held waiting messages instead
    of starting the oldest one; the new message itself is new work
    behind the run that could not be stopped and runs once that run
    is stopped by hand."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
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
            failing.run_ids.clear()
            later = _accept(launcher, chat.id, "later")
            # The held waiting messages ended; the new message waits
            # behind the run that could not be stopped.
            for run_id in (second, third):
                assert _status(settings, run_id) == "error"
                assert run_events(settings, run_id) == [("error", "interrupted")]
            assert _status(settings, later) == "queued"
            assert provider.prompts == ["first"]
            assert await launcher.stop(first, reason="owner") == "stopped"
            await asyncio.wait_for(provider.completed("later").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "later"]
            assert _status(settings, later) == "done"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_after_a_double_failure_a_hand_stop_ends_the_held_waiting(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Decision D clarification: stopping the failed run by hand
    advances the chat by ending the snapshot's held waiting
    messages, never by starting the oldest one."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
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
            failing.run_ids.clear()
            assert await launcher.stop(first, reason="owner") == "stopped"
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            for run_id in (first, second, third):
                assert _status(settings, run_id) == "error"
                assert run_events(settings, run_id) == [("error", "interrupted")]
            assert provider.prompts == ["first"]
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_held_end_write_that_fails_again_is_retried(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    """Decision D clarification: when ending a held waiting message
    fails again on the owner's next message, it stays waiting, the
    new message stays queued behind it, and the advance retry ends
    it once the store works; neither held message ever starts."""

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
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            failing.run_ids.update({first, second})
            with pytest.raises(run_launch.StopAllIncomplete):
                await launcher.stop_all()
            # The running run could end now; the held waiting end
            # still fails, so the owner's message queues and a retry
            # is scheduled instead of the held message starting.
            failing.run_ids.discard(first)
            later = _accept(launcher, chat.id, "later")
            assert _status(settings, second) == "queued"
            assert _status(settings, later) == "queued"
            assert provider.prompts == ["first"]
            assert launcher.advances.retrying() == frozenset({chat.id})
            failing.run_ids.clear()
            timers.fire_all()
            assert _status(settings, second) == "error"
            assert run_events(settings, second) == [("error", "interrupted")]
            assert _status(settings, later) == "queued"
            assert await launcher.stop(first, reason="owner") == "stopped"
            await asyncio.wait_for(provider.completed("later").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert provider.prompts == ["first", "later"]
            assert _status(settings, later) == "done"
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
