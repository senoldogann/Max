"""Held provider, store-write gates and recording push for the run-stop tests."""

import asyncio
import logging
import sqlite3
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import TYPE_CHECKING, cast

from pytest import MonkeyPatch

from maxd.api.run_launch import RunLauncher
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    McpConnection,
    Provider,
    RunEvent,
    StreamEvent,
    TextDelta,
)
from maxd.settings import Settings
from maxd.store import Run, RunStore
from maxd.store.approvals import ApprovalStore
from support.run_lifecycle import due_clock
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS

if TYPE_CHECKING:
    from maxd.notify.live_activity_plan import RunOrigin
    from maxd.notify.notifier import PushNotifier


class HeldProvider:
    """Holds the named prompts until released or cancelled; others finish.

    With ``pending_delta`` a held prompt first yields one delta, so a test can
    hold that delta's store write while stops arrive. With ``hold_cancel``
    the cancellation itself waits, so a test can kill the Stop request while
    the run task is still unwinding. Callers pass both flags every time.
    """

    def __init__(self, held: set[str], pending_delta: bool, hold_cancel: bool) -> None:
        self._held = held
        self._pending_delta = pending_delta
        self._hold_cancel = hold_cancel
        self.prompts: list[str] = []
        self.cancellations = 0
        self.cancelled = asyncio.Event()
        self.cancel_release = asyncio.Event()
        self._started: dict[str, asyncio.Event] = {}
        self._release: dict[str, asyncio.Event] = {}
        self._completed: dict[str, asyncio.Event] = {}

    def started(self, prompt: str) -> asyncio.Event:
        return self._started.setdefault(prompt, asyncio.Event())

    def completed(self, prompt: str) -> asyncio.Event:
        return self._completed.setdefault(prompt, asyncio.Event())

    def release(self, prompt: str) -> None:
        self._release.setdefault(prompt, asyncio.Event()).set()

    def release_all(self) -> None:
        self.cancel_release.set()
        for prompt in self._held:
            self.release(prompt)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        prompt = owner_text(messages[-1])
        self.prompts.append(prompt)
        if prompt in self._held:
            self.started(prompt).set()
            if self._pending_delta:
                yield TextDelta("pending")
            try:
                await self._release.setdefault(prompt, asyncio.Event()).wait()
            except asyncio.CancelledError:
                self.cancellations += 1
                self.cancelled.set()
                if self._hold_cancel:
                    await self.cancel_release.wait()
                raise
        self.completed(prompt).set()
        yield TextDelta(f"reply to {prompt}")
        yield Done()


class AppendGate:
    """Holds the store write of the ``pending`` delta until released."""

    def __init__(self, monkeypatch: MonkeyPatch) -> None:
        self.started = threading.Event()
        self.release = threading.Event()
        original = RunStore.append_event

        def gated(store: RunStore, run_id: str, event: RunEvent) -> int:
            if isinstance(event, TextDelta) and event.text == "pending":
                self.started.set()
                self.release.wait(HANG_GUARD_SECONDS)
            return original(store, run_id, event)

        monkeypatch.setattr(RunStore, "append_event", gated)

    async def wait_started(self) -> None:
        assert await asyncio.to_thread(self.started.wait, HANG_GUARD_SECONDS)


class GetRunGate:
    """Counts ``RunStore.get_run`` calls, so a test can tell who read the run.

    With ``hold`` the first read's result is held until ``release``, so a
    test knows the reader saw the run as it was before the gate opened.
    Callers pass the flag every time.
    """

    def __init__(self, monkeypatch: MonkeyPatch, hold: bool) -> None:
        self.calls: int = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self._lock = threading.Lock()
        original = RunStore.get_run

        def counted(store: RunStore, run_id: str) -> Run | None:
            with self._lock:
                self.calls += 1
                first = self.calls == 1
            result = original(store, run_id)
            if first:
                self.entered.set()
                if hold:
                    self.release.wait(HANG_GUARD_SECONDS)
            return result

        monkeypatch.setattr(RunStore, "get_run", counted)


class TryEndGate:
    """Holds one run's terminal write, and can make it raise first.

    ``hold_run_id`` names the run whose ``try_end_run`` waits for
    ``release`` (``None`` holds none); ``failures`` is how many calls raise
    a store error before the real write runs. Callers pass both every time.
    """

    def __init__(self, monkeypatch: MonkeyPatch, hold_run_id: str | None, failures: int) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self.committed = threading.Event()
        self.calls = 0
        self._failures = failures
        self._lock = threading.Lock()
        original = RunStore.try_end_run

        def gated(store: RunStore, run_id: str, event: Error) -> bool:
            with self._lock:
                self.calls += 1
                fail = self._failures > 0
                if fail:
                    self._failures -= 1
            if run_id == hold_run_id:
                self.entered.set()
                self.release.wait(HANG_GUARD_SECONDS)
            if fail:
                raise sqlite3.OperationalError("terminal write failed")
            result = original(store, run_id, event)
            if result:
                self.committed.set()
            return result

        monkeypatch.setattr(RunStore, "try_end_run", gated)

    async def wait_entered(self) -> None:
        assert await asyncio.to_thread(self.entered.wait, HANG_GUARD_SECONDS)

    async def wait_committed(self) -> None:
        assert await asyncio.to_thread(self.committed.wait, HANG_GUARD_SECONDS)


class WatchdogGate:
    """Holds the watchdog timer of exactly ``limit`` seconds until released.

    The watchdog sleeps through ``asyncio.sleep`` like everything else, so
    only the sleep of the test's unique limit is held; every other sleep
    runs as usual. That forces who goes first, owner stop or watchdog,
    however slow the runner is.
    """

    def __init__(self, monkeypatch: MonkeyPatch, limit: float) -> None:
        self.release = asyncio.Event()
        original = asyncio.sleep

        async def gated[T](delay: float, result: T | None = None) -> T | None:
            if delay == limit:
                await self.release.wait()
                return result
            return await original(delay, result)

        monkeypatch.setattr(asyncio, "sleep", gated)


class HeldPush:
    """A push notifier that behaves like the product: ``run_ended`` only
    queues a delivery and returns at once; it records the call."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def run_ended(
        self,
        record: Run,
        event: Done | Error,
        reply: str,
        owner_visible: bool,
        schedule_failures: int | None,
    ) -> None:
        self.calls.append(record.id)

    def live_activity_spawned(self, run: Run, kind: "RunOrigin", owner_visible: bool) -> None:
        """The launcher registers every spawn; this fake has no live activity."""


def stop_settings(tmp_path: Path) -> Settings:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    return settings


def stop_launcher(
    settings: Settings, provider: Provider, limits: RunLimits, notify: HeldPush | None
) -> RunLauncher:
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    broker.notify = cast("PushNotifier | None", notify)
    return RunLauncher(
        settings,
        provider,
        lambda: None,
        None,
        broker,
        limits,
        due_clock(),
        None,
        disabled_keep_awake(),
    )


def stop_limits(chat: float, scheduled: float) -> RunLimits:
    return RunLimits(
        chat_seconds=chat,
        scheduled_seconds=scheduled,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
        advance_retry_seconds=(0.0, 0.0, 0.0),
    )


def run_events(settings: Settings, run_id: str) -> list[tuple[str, object]]:
    return [
        (event.type, event.data.get("code"))
        for event in RunStore(settings.database_path).list_events(run_id, 0)
    ]


async def entered() -> None:
    """Yield once round the ready queue.

    A task created before this call runs until its first await before the
    marker runs, so a stop created just before has entered the launcher
    (joined or started the finalization) when this returns.
    """
    marker = asyncio.Event()

    async def mark() -> None:
        marker.set()

    task = asyncio.create_task(mark())
    await asyncio.wait_for(marker.wait(), HANG_GUARD_SECONDS)
    await task


async def wait_cancelling(task: asyncio.Task[None]) -> None:
    """Wait until a cancellation has been requested of ``task``.

    A finalization's store read returns through ``call_soon_threadsafe``,
    so yielding once does not prove it cancelled the run task; this
    waits for the request itself, however slow the runner is.
    """

    async def poll() -> None:
        while task.cancelling() == 0:
            await entered()

    await asyncio.wait_for(poll(), HANG_GUARD_SECONDS)


class WatchdogLog(logging.Handler):
    """Sets an event when a watchdog fires, before it joins the finalization."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.fired = asyncio.Event()

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage() == "run_timed_out":
            self.fired.set()
