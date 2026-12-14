"""Store-error doubles for the chat queue retry tests."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.providers.base import Error
from maxd.store import ConversationStore, Message, RunStore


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


class _HeldTimer:
    """One captured ``call_later``: fires only when the test says, if at all."""

    def __init__(self, callback: Callable[..., object], args: tuple[object, ...]) -> None:
        self._callback = callback
        self._args = args
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def cancelled(self) -> bool:
        return self._cancelled

    def fire(self) -> None:
        if not self._cancelled:
            self._callback(*self._args)


class HeldTimers:
    """Captures the running loop's ``call_later`` timers instead of arming them.

    Retry schedules then run exactly when the test fires them, and a
    timer the code cancelled stays cancelled when fired. Only
    ``call_later`` is captured; ``asyncio.sleep`` and timeouts use
    ``call_at`` and keep working.
    """

    def __init__(self, monkeypatch: MonkeyPatch) -> None:
        self.timers: list[_HeldTimer] = []
        loop = asyncio.get_running_loop()
        monkeypatch.setattr(loop, "call_later", self._call_later)

    def _call_later(
        self, _delay: float, callback: Callable[..., object], *args: object
    ) -> asyncio.TimerHandle:
        timer = _HeldTimer(callback, args)
        self.timers.append(timer)
        return cast("asyncio.TimerHandle", timer)

    def fire_all(self) -> None:
        """Fire every timer captured so far, in the order they were set."""
        timers, self.timers = self.timers, []
        for timer in timers:
            timer.fire()

    def fire_next(self) -> None:
        """Fire the oldest captured timer, leaving the later ones held."""
        self.timers.pop(0).fire()


class FlakyInterrupt:
    """Makes the first ``failures`` end writes of one run raise ``database is locked``."""

    def __init__(self, monkeypatch: MonkeyPatch, run_id: str, failures: int) -> None:
        self.calls = 0
        self._run_id = run_id
        self._failures = failures
        original = RunStore.try_interrupt_run

        def flaky(store: RunStore, ended: str, message: str) -> bool:
            if ended == self._run_id:
                self.calls += 1
                if self.calls <= self._failures:
                    raise sqlite3.OperationalError("database is locked")
            return original(store, ended, message)

        monkeypatch.setattr(RunStore, "try_interrupt_run", flaky)


class FlakyWaiting:
    """Makes the listed ``waiting_chats`` calls raise ``database is locked``."""

    def __init__(self, monkeypatch: MonkeyPatch, failing: frozenset[int]) -> None:
        self.calls = 0
        self._failing = failing
        original = run_launch.waiting_chats

        def flaky(path: Path) -> list[str]:
            self.calls += 1
            if self.calls in self._failing:
                raise sqlite3.OperationalError("database is locked")
            return original(path)

        monkeypatch.setattr(run_launch, "waiting_chats", flaky)


class FailingEnd:
    """Makes both end writes raise for the runs in ``run_ids`` while they stay there."""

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


def break_first_history_read(monkeypatch: MonkeyPatch) -> None:
    """The first claimed start fails reading its history, as in task 411's review."""
    original = ConversationStore.list_messages

    def broken(store: ConversationStore, conversation_id: str) -> list[Message]:
        monkeypatch.setattr(ConversationStore, "list_messages", original)
        raise sqlite3.OperationalError("cannot read after claim")

    monkeypatch.setattr(ConversationStore, "list_messages", broken)


class BrokenHistoryReads:
    """Makes the first ``failures`` claimed starts fail reading their history."""

    def __init__(self, monkeypatch: MonkeyPatch, failures: int) -> None:
        self.calls = 0
        self._failures = failures
        original = ConversationStore.list_messages

        def broken(store: ConversationStore, conversation_id: str) -> list[Message]:
            self.calls += 1
            if self.calls <= self._failures:
                raise sqlite3.OperationalError("cannot read after claim")
            return original(store, conversation_id)

        monkeypatch.setattr(ConversationStore, "list_messages", broken)
