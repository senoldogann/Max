"""Held provider and store-write gate for the run-stop finalization tests."""

import asyncio
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch

from maxd.api.run_launch import RunLauncher
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.approvals import ApprovalStore
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


class HeldProvider:
    """Holds the named prompts until released or cancelled; others finish.

    With ``pending_delta`` a held prompt first yields one delta, so a test can
    hold that delta's store write while stops arrive. With ``hold_cancel``
    the cancellation itself waits, so a test can kill the Stop request while
    the run task is still unwinding.
    """

    def __init__(
        self, held: set[str], pending_delta: bool = False, hold_cancel: bool = False
    ) -> None:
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
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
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

        def gated(store: RunStore, run_id: str, event: object) -> int:
            if isinstance(event, TextDelta) and event.text == "pending":
                self.started.set()
                self.release.wait(HANG_GUARD_SECONDS)
            return original(store, run_id, cast("TextDelta", event))

        monkeypatch.setattr(RunStore, "append_event", gated)

    async def wait_started(self) -> None:
        assert await asyncio.to_thread(self.started.wait, HANG_GUARD_SECONDS)


def stop_settings(tmp_path: Path) -> Settings:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    return settings


def stop_launcher(settings: Settings, provider: HeldProvider, limits: RunLimits) -> RunLauncher:
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    return RunLauncher(
        settings,
        provider,
        lambda: None,
        None,
        broker,
        limits,
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


def stop_limits(chat: float = 60, scheduled: float = 60) -> RunLimits:
    return RunLimits(
        chat_seconds=chat,
        scheduled_seconds=scheduled,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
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
