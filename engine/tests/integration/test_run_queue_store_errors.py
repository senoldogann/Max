"""A transient store error in a queue advance never strands the next message.

Task 411 (audit M21): the claim of the next queued message can fail with a
store error inside a run's done callback, inside a stop's finalization or
inside ``resume_queue``. Each is retried on the launcher's bounded schedule
(zero delays here), so the next message starts with no outside event.
Real SQLite; the failing claim is the real one behind a counter.
"""

import asyncio
import logging
import sqlite3
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.api.run_limits import RunLimits
from maxd.providers.base import Error
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore
from maxd.store.chat_queue import accept_chat_message
from support.run_stop import (
    HeldProvider,
    run_events,
    stop_launcher,
    stop_limits,
    stop_settings,
)
from support.waits import HANG_GUARD_SECONDS


class FlakyClaim:
    """Makes the listed calls of ``claim_next_chat_message`` raise ``database is locked``.

    Calls count from 1 across every conversation; ``failing`` names the
    call numbers that raise, and every other call runs the real claim.
    """

    def __init__(self, monkeypatch: MonkeyPatch, failing: frozenset[int]) -> None:
        self.calls: list[str] = []
        self._failing = failing
        original = run_launch.claim_next_chat_message

        def flaky(path: Path, conversation_id: str) -> Run | None:
            self.calls.append(conversation_id)
            if len(self.calls) in self._failing:
                raise sqlite3.OperationalError("database is locked")
            return original(path, conversation_id)

        monkeypatch.setattr(run_launch, "claim_next_chat_message", flaky)


class FlakyChatClaim:
    """Makes the first ``failures`` claims for one conversation raise ``database is locked``."""

    def __init__(self, monkeypatch: MonkeyPatch, conversation_id: str, failures: int) -> None:
        self.calls: list[str] = []
        self._failures = failures
        original = run_launch.claim_next_chat_message

        def flaky(path: Path, claimed: str) -> Run | None:
            self.calls.append(claimed)
            if claimed == conversation_id and self._failures > 0:
                self._failures -= 1
                raise sqlite3.OperationalError("database is locked")
            return original(path, claimed)

        monkeypatch.setattr(run_launch, "claim_next_chat_message", flaky)


class LogEvent(logging.Handler):
    """Sets an event when a record with ``message`` is logged."""

    def __init__(self, message: str) -> None:
        super().__init__(level=logging.DEBUG)
        self._message = message
        self.seen = asyncio.Event()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() == self._message:
            self.records.append(record)
            self.seen.set()


def _terminal_count(settings: Settings, run_id: str) -> int:
    return sum(1 for kind, _ in run_events(settings, run_id) if kind in ("done", "error"))


def _status(settings: Settings, run_id: str) -> str:
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    return run.status


def test_a_claim_error_in_the_done_callback_still_starts_the_next_message(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        # Calls 1 and 2 are the two admissions; call 3 is the done callback's.
        claims = FlakyClaim(monkeypatch, frozenset({3}))
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None)
            second = launcher.interactive(chat.id, "second", None)
            assert first is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            provider.release("first")
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert len(claims.calls) >= 4
            assert run_events(settings, first)[-1] == ("done", None)
            assert run_events(settings, second)[-1] == ("done", None)
            assert _terminal_count(settings, first) == 1
            assert _terminal_count(settings, second) == 1
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_resume_queue_continues_after_one_chat_fails(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        conversations = ConversationStore(settings.database_path)
        one = conversations.create_conversation("one")
        two = conversations.create_conversation("two")
        # Durable queued messages as a restart finds them: accepted, never claimed.
        a = accept_chat_message(settings.database_path, one.id, "a", settings.provider, None)
        b = accept_chat_message(settings.database_path, two.id, "b", settings.provider, None)
        assert a is not None and b is not None
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        # The chat resume_queue visits first fails twice, so on the base the
        # loop aborts before the other chat.
        failing_chat = run_launch.waiting_chats(settings.database_path)[0]
        claims = FlakyChatClaim(monkeypatch, failing_chat, 2)
        try:
            launcher.resume_queue()
            await asyncio.wait_for(provider.completed("a").wait(), HANG_GUARD_SECONDS)
            await asyncio.wait_for(provider.completed("b").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert claims.calls.count(failing_chat) >= 3
            assert run_events(settings, a)[-1] == ("done", None)
            assert run_events(settings, b)[-1] == ("done", None)
        finally:
            await launcher.close()

    asyncio.run(scenario())


def test_a_stop_whose_advance_fails_still_reports_stopped(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        # Calls 1 and 2 are the two admissions; call 3 is the finalization's advance.
        claims = FlakyClaim(monkeypatch, frozenset({3}))
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None)
            second = launcher.interactive(chat.id, "second", None)
            assert first is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            assert await launcher.stop(first) == "stopped"
            await asyncio.wait_for(provider.completed("second").wait(), HANG_GUARD_SECONDS)
            await asyncio.gather(*launcher.tasks, return_exceptions=True)
            assert len(claims.calls) >= 4
            assert run_events(settings, first) == [("error", "interrupted")]
            assert run_events(settings, second)[-1] == ("done", None)
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def _limits(retries: tuple[float, ...]) -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
        advance_retry_seconds=retries,
    )


def test_an_advance_that_keeps_failing_gives_up_once_the_schedule_is_used(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        launcher = stop_launcher(settings, provider, _limits((0.0, 0.0)), None)
        # Every claim after the two admissions fails: the done callback's
        # and both retries.
        claims = FlakyClaim(monkeypatch, frozenset({3, 4, 5}))
        failed = LogEvent("chat_advance_failed")
        retried = LogEvent("chat_advance_retry")
        logger = logging.getLogger("maxd.api.chat_advance")
        logger.addHandler(failed)
        logger.addHandler(retried)
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None)
            second = launcher.interactive(chat.id, "second", None)
            assert first is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            provider.release("first")
            await asyncio.wait_for(failed.seen.wait(), HANG_GUARD_SECONDS)
            assert len(claims.calls) == 5
            assert [record.__dict__["attempt"] for record in retried.records] == [1, 2]
            assert len(failed.records) == 1
            assert failed.records[0].__dict__["conversation_id"] == chat.id
            assert launcher.advances.retrying() == frozenset()
            assert _status(settings, second) == "queued"
            assert provider.prompts == ["first"]
        finally:
            logger.removeHandler(failed)
            logger.removeHandler(retried)
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_close_cancels_a_pending_advance_retry(tmp_path: Path, monkeypatch: MonkeyPatch) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"first"}, False, False)
        # The retry is an hour out, so only close can end it.
        launcher = stop_launcher(settings, provider, _limits((3600.0,)), None)
        retried = LogEvent("chat_advance_retry")
        logger = logging.getLogger("maxd.api.chat_advance")
        logger.addHandler(retried)
        _ = FlakyClaim(monkeypatch, frozenset({3}))
        try:
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            first = launcher.interactive(chat.id, "first", None)
            second = launcher.interactive(chat.id, "second", None)
            assert first is not None and second is not None
            await asyncio.wait_for(provider.started("first").wait(), HANG_GUARD_SECONDS)
            provider.release("first")
            await asyncio.wait_for(retried.seen.wait(), HANG_GUARD_SECONDS)
            assert launcher.advances.retrying() == frozenset({chat.id})
            await launcher.close()
            assert launcher.advances.retrying() == frozenset()
            assert _status(settings, second) == "queued"
            assert provider.prompts == ["first"]
        finally:
            logger.removeHandler(retried)
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_stop_all_drops_the_pending_retry_of_a_chat_it_could_not_stop(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({"waiting"}, False, False)
        # The retry is an hour out, so only stop-all can end it.
        launcher = stop_launcher(settings, provider, _limits((3600.0,)), None)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        waiting = accept_chat_message(
            settings.database_path, chat.id, "waiting", settings.provider, None
        )
        assert waiting is not None
        _ = FlakyClaim(monkeypatch, frozenset({1}))
        end_run = RunStore.try_end_run

        def failing_end(store: RunStore, run_id: str, event: Error) -> bool:
            if run_id == waiting:
                raise sqlite3.OperationalError("disk I/O error")
            return end_run(store, run_id, event)

        try:
            launcher.resume_queue()
            assert launcher.advances.retrying() == frozenset({chat.id})
            monkeypatch.setattr(RunStore, "try_end_run", failing_end)
            with pytest.raises(run_launch.StopAllIncomplete) as raised:
                await launcher.stop_all()
            assert raised.value.run_ids == (waiting,)
            # The message stop-all could not stop must not start later from
            # a retry that was already scheduled.
            assert launcher.advances.retrying() == frozenset()
            assert _status(settings, waiting) == "queued"
            assert provider.prompts == []
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_a_defect_in_the_advance_is_raised_not_retried(
    tmp_path: Path, monkeypatch: MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider(set(), False, False)
        launcher = stop_launcher(settings, provider, _limits((3600.0,)), None)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        waiting = accept_chat_message(
            settings.database_path, chat.id, "waiting", settings.provider, None
        )
        assert waiting is not None

        def broken(_path: Path, _conversation_id: str) -> Run | None:
            raise sqlite3.ProgrammingError("Incorrect number of bindings supplied")

        monkeypatch.setattr(run_launch, "claim_next_chat_message", broken)
        try:
            with pytest.raises(sqlite3.ProgrammingError):
                launcher.resume_queue()
            assert launcher.advances.retrying() == frozenset()
        finally:
            await launcher.close()

    asyncio.run(scenario())
