"""A queue advance defect names its chat in the log before it is raised.

Task 473 item 2, from the review of PR #337: a store error that is not
transient, raised inside a run's done callback or a retry timer, was
logged only by asyncio's "Exception in callback" line, without the chat.
"""

import asyncio
import logging
import sqlite3

import pytest

from maxd.api.chat_advance import ChatAdvances
from support.queue_errors import HeldTimers
from support.waits import HANG_GUARD_SECONDS


def _end_failed_start(_run_id: str) -> None:
    """The run bookkeeping is not under test here."""


def _failed(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.getMessage() == "chat_advance_failed"]


def test_a_defect_is_logged_with_its_chat_and_raised(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(_conversation_id: str) -> None:
        raise sqlite3.ProgrammingError("Incorrect number of bindings supplied")

    advances = ChatAdvances(broken, (0.0,), _end_failed_start)
    with (
        caplog.at_level(logging.DEBUG, logger="maxd.api.chat_advance"),
        pytest.raises(sqlite3.ProgrammingError),
    ):
        advances.advance("chat-1")
    failed = _failed(caplog)
    assert len(failed) == 1
    assert failed[0].__dict__["conversation_id"] == "chat-1"
    assert failed[0].__dict__["attempt"] == 1
    assert failed[0].__dict__["error_type"] == "ProgrammingError"
    assert advances.retrying() == frozenset()


def test_a_defect_on_the_retry_timer_is_logged_with_its_chat(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls = 0

    def flaky_then_broken(_conversation_id: str) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise sqlite3.OperationalError("database is locked")
        raise sqlite3.DatabaseError("database disk image is malformed")

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        seen: list[dict[str, object]] = []
        loop.set_exception_handler(lambda _loop, context: seen.append(context))
        advances = ChatAdvances(flaky_then_broken, (0.0,), _end_failed_start)
        advances.advance("chat-2")
        # The retry timer raises; asyncio hands it to the exception handler.
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not seen:
                await asyncio.sleep(0)
        assert isinstance(seen[0]["exception"], sqlite3.DatabaseError)
        assert advances.retrying() == frozenset()

    with caplog.at_level(logging.DEBUG, logger="maxd.api.chat_advance"):
        asyncio.run(scenario())
    failed = _failed(caplog)
    assert len(failed) == 1
    assert failed[0].__dict__["conversation_id"] == "chat-2"
    assert failed[0].__dict__["attempt"] == 2
    assert failed[0].__dict__["error_type"] == "DatabaseError"


def test_advance_failed_keeps_the_retry_already_pending(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 587 (b): ``advance_failed`` for a chat whose retry is
    already pending schedules no second retry and logs no second
    warning; the pending retry is the one that advances the chat."""
    calls: list[str] = []

    def flaky(conversation_id: str) -> None:
        calls.append(conversation_id)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")

    async def scenario() -> None:
        timers = HeldTimers(monkeypatch)
        advances = ChatAdvances(flaky, (3600.0,), _end_failed_start)
        advances.advance("chat-3")
        assert advances.retrying() == frozenset({"chat-3"})
        assert len(timers.timers) == 1
        advances.advance_failed("chat-3", sqlite3.OperationalError("database is locked"))
        assert advances.retrying() == frozenset({"chat-3"})
        assert len(timers.timers) == 1
        timers.fire_all()
        assert calls == ["chat-3", "chat-3"]
        assert advances.retrying() == frozenset()
        # With nothing pending, advance_failed schedules the retry.
        advances.advance_failed("chat-4", sqlite3.OperationalError("database is locked"))
        assert advances.retrying() == frozenset({"chat-4"})
        timers.fire_all()
        assert calls == ["chat-3", "chat-3", "chat-4"]

    with caplog.at_level(logging.DEBUG, logger="maxd.api.chat_advance"):
        asyncio.run(scenario())
    retries = [record for record in caplog.records if record.getMessage() == "chat_advance_retry"]
    assert [record.__dict__["conversation_id"] for record in retries] == ["chat-3", "chat-4"]
