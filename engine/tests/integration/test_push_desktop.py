"""Pushes for a scheduled desktop run that the Mac cannot start.

A recording sender stands in for APNs and a stub refuses the desktop, so
nothing here needs a key, a Mac or a network. The stores, the broker and
the launcher are the real ones. The reasons are the three that
``maxd.desktop.screen.require_ready`` raises.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.run_tokens import RunTokens
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.desktop.service import DesktopError
from maxd.json_types import JsonObject
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.notify.notifier import PushNotifier, drain
from maxd.notify.sender import Delivery, PushOptions
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.run_watchers import RunWatchers
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import PushEnvironment, Settings
from maxd.store import DeviceTokenStore, Run, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
_DUE = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)
_PROMPT = "Reply to the invoice in Mail"
_APPROVAL_SECONDS = 600.0
_DEVICE = "ab" * 32

#: A lost Screen Recording grant, a locked screen and a sleeping display.
_GRANT = "Allow Screen & System Audio Recording for Max in System Settings."
_LOCKED = "Unlock the Mac before using desktop controls."
_ASLEEP = "Wake the Mac display before using desktop controls."

_Sent = tuple[str, PushEnvironment, PushOptions, JsonObject]


class _FinishingProvider:
    """One text delta, then the terminal event the test asks for."""

    def __init__(self, event: Done | Error) -> None:
        self._event = event

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("Replied to the invoice.")
        yield self._event


class _RecordingSender:
    """A sender that records, and can fail the way a broken peer would."""

    def __init__(self, delivery: Delivery | None) -> None:
        self.sent: list[_Sent] = []
        self._delivery: Delivery | None = delivery

    async def send(
        self,
        device_token: str,
        environment: PushEnvironment,
        options: PushOptions,
        payload: JsonObject,
    ) -> Delivery:
        self.sent.append((device_token, environment, options, payload))
        delivery = self._delivery
        if delivery is None:
            raise RuntimeError("the peer is gone")
        return delivery

    async def aclose(self) -> None:
        return None


class _ToggleDesktop:
    """Refuse a desktop run while ``reason`` is set, the way a lost grant does."""

    def __init__(self, reason: str | None) -> None:
        self.reason = reason

    def __call__(self) -> None:
        if self.reason is not None:
            raise DesktopError(self.reason)


@dataclass(frozen=True, slots=True)
class _Fixture:
    settings: Settings
    sender: _RecordingSender
    notifier: PushNotifier
    launcher: RunLauncher
    schedules: ScheduleStore


def _build(
    settings: Settings,
    event: Done | Error,
    delivery: Delivery | None,
    desktop: Callable[[], None],
) -> _Fixture:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    devices = DeviceTokenStore(settings.database_path)
    devices.initialize()
    device_id = devices.device_id(devices.create_device_token("fixture phone"))
    assert device_id is not None
    devices.set_push_token(device_id, _DEVICE, "sandbox")
    schedules = ScheduleStore(settings.database_path)
    sender = _RecordingSender(delivery)
    notifier = PushNotifier(
        sender,
        devices,
        schedules,
        _APPROVAL_SECONDS,
        RunWatchers(),
        PushPreferenceStore(settings.database_path),
    )
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
    broker.notify = notifier
    launcher = RunLauncher(
        settings,
        _FinishingProvider(event),
        desktop,
        RunToolAccess(
            "http://127.0.0.1:1/mcp",
            RunTokens(),
        ),
        broker,
        RUN_LIMITS,
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )
    return _Fixture(settings, sender, notifier, launcher, schedules)


def _last_run_id(settings: Settings) -> str:
    with connect(settings.database_path) as db:
        row = db.execute("SELECT id FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
    return cast(str, row[0])


async def _settle(fixture: _Fixture) -> None:
    """Wait for the run tasks, which push after the run is stored, then their pushes."""
    await drain(set(fixture.launcher.tasks))
    await fixture.notifier.wait_idle()


async def _wait_finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


def _alert(payload: JsonObject) -> JsonObject:
    aps = cast(JsonObject, payload["aps"])
    return cast(JsonObject, aps["alert"])


def _queue(fixture: _Fixture, needs_desktop: bool) -> str:
    """Create a due schedule, launch its run and return the run id."""
    schedule = fixture.schedules.create(
        ScheduleSpec(
            prompt=_PROMPT,
            kind="once",
            run_at=_DUE,
            approval_mode="full_auto",
            needs_desktop=needs_desktop,
        ),
        _NOW,
    )
    fixture.launcher.scheduled(DueSlot(schedule, _DUE))
    return _last_run_id(fixture.settings)


def _blocked_bodies(sender: _RecordingSender) -> list[str]:
    return [
        str(_alert(sent[3])["body"])
        for sent in sender.sent
        if sent[3].get("kind") != "background"
        and _alert(sent[3]).get("title-loc-key") == "Max is blocked"
    ]


@pytest.mark.parametrize("reason", (_GRANT, _LOCKED, _ASLEEP), ids=("grant", "locked", "asleep"))
def test_a_desktop_run_that_cannot_start_pushes_why(tmp_path: Path, reason: str) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", _ToggleDesktop(reason))
        run_id = _queue(fixture, True)
        run = await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        # The run ends once, with the reason the Mac gave.
        assert run.status == "error"
        [event] = RunStore(fixture.settings.database_path).list_events(run_id, 0)
        assert event.type == "error" and str(event.data["message"]) == reason

        assert len(fixture.sender.sent) == 1
        [_, environment, options, payload] = fixture.sender.sent[0]
        assert environment == "sandbox"
        assert options == PushOptions(None, None)
        assert _alert(payload)["title-loc-key"] == "Max is blocked"
        assert _alert(payload)["body"] == reason
        assert payload["run_id"] == run_id

    asyncio.run(scenario())


def test_a_second_block_before_a_success_adds_no_push(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", _ToggleDesktop(_GRANT))
        await _wait_finished(fixture.settings, _queue(fixture, True))
        await _settle(fixture)
        second = await _wait_finished(fixture.settings, _queue(fixture, True))
        await _settle(fixture)

        assert second.status == "error"
        assert _blocked_bodies(fixture.sender) == [_GRANT]

    asyncio.run(scenario())


def test_a_successful_desktop_run_ends_the_window(tmp_path: Path) -> None:
    async def scenario() -> None:
        desktop = _ToggleDesktop(_LOCKED)
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", desktop)
        await _wait_finished(fixture.settings, _queue(fixture, True))
        await _settle(fixture)

        # The owner unlocks the Mac, so the next desktop run succeeds.
        desktop.reason = None
        await _wait_finished(fixture.settings, _queue(fixture, True))
        await _settle(fixture)

        # The grant is lost later on, so the owner hears about it again.
        desktop.reason = _GRANT
        await _wait_finished(fixture.settings, _queue(fixture, True))
        await _settle(fixture)

        assert _blocked_bodies(fixture.sender) == [_LOCKED, _GRANT]

    asyncio.run(scenario())


def test_a_usage_block_and_a_desktop_block_both_push(tmp_path: Path) -> None:
    async def scenario() -> None:
        quota = Error("quota", "The five-hour limit is used up.")
        fixture = _build(Settings(data_dir=tmp_path), quota, "sent", _ToggleDesktop(None))
        record = await _wait_finished(fixture.settings, _queue(fixture, False))
        await _settle(fixture)

        await fixture.notifier.desktop_blocked(record, _ASLEEP, True)
        await _settle(fixture)

        assert _blocked_bodies(fixture.sender) == [quota.message, _ASLEEP]

    asyncio.run(scenario())


def test_an_internal_desktop_run_never_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", _ToggleDesktop(None))
        record = await _wait_finished(fixture.settings, _queue(fixture, False))
        await _settle(fixture)
        before = len(fixture.sender.sent)

        await fixture.notifier.desktop_blocked(record, _GRANT, False)
        await _settle(fixture)

        assert len(fixture.sender.sent) == before

    asyncio.run(scenario())


def test_a_failed_push_leaves_the_blocked_run_closed(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), None, _ToggleDesktop(_ASLEEP))
        run_id = _queue(fixture, True)
        run = await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        assert run.status == "error"
        assert len(fixture.sender.sent) == 1

    asyncio.run(scenario())
