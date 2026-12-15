"""The shared fixture behind the push tests.

A recording sender stands in for APNs, so nothing here needs a key or a
network. The stores, the broker and the launcher are the real ones.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.registry import ToolRegistry, ToolResult, ToolSpec
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.json_types import JsonObject
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.notify.notifier import PushNotifier, drain
from maxd.notify.sender import Delivery, PushOptions
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.run_watchers import RunWatchers
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import PushEnvironment, Settings
from maxd.store import DeviceTokenStore, Run, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from support.waits import HANG_GUARD_SECONDS

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
DUE = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)
PROMPT = "Check the inbox"
APPROVAL_SECONDS = 600.0
MCP_URL = "http://127.0.0.1:1/mcp"
DEVICE_A = "ab" * 32
DEVICE_B = "cd" * 32
Sent = tuple[str, PushEnvironment, PushOptions, JsonObject]


class FinishingProvider:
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
        yield TextDelta("Checked the inbox: 3 new messages.")
        yield self._event


class AskingProvider:
    """One risky fixture action per run, asked through the real gate."""

    def __init__(self, gate: ApprovalGate, tokens: RunTokens) -> None:
        self._gate = gate
        self._tokens = tokens
        self.registry = ToolRegistry(
            ((ToolSpec("fixture_send", "Fixture action.", {"type": "object"}), self._tool),)
        )

    async def _tool(self, run: RunContext, args: JsonObject) -> ToolResult:
        target = ToolTarget("https://mail.example/", "click", "button", str(args["name"]))
        decision = await self._gate.check(run, "browser_act", target)
        if reason := decision.refusal("The action was not allowed."):
            return ToolResult(reason, True)
        return ToolResult("sent in fixture", False)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self._tokens.resolve(mcp.token)
        assert run is not None
        result = await self.registry.call(run, "fixture_send", {"name": "Send reply"})
        yield TextDelta(result.text)
        yield Done()


class RecordingSender:
    """A sender that records, and can fail the way a broken peer would."""

    def __init__(self, delivery: Delivery | None) -> None:
        self.sent: list[Sent] = []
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


@dataclass(frozen=True, slots=True)
class PushFixture:
    settings: Settings
    devices: DeviceTokenStore
    schedules: ScheduleStore
    sender: RecordingSender
    notifier: PushNotifier
    broker: ApprovalBroker
    launcher: RunLauncher
    device_id: int
    watchers: RunWatchers


def desktop_ready() -> None:
    return None


def build(
    settings: Settings, event: Done | Error, delivery: Delivery | None, tokens: int
) -> PushFixture:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    devices = DeviceTokenStore(settings.database_path)
    devices.initialize()
    token = devices.create_device_token("fixture phone")
    device_id = devices.device_id(token)
    assert device_id is not None
    if tokens:
        devices.set_push_token(device_id, DEVICE_A, "sandbox")
    if tokens > 1:
        second = devices.device_id(devices.create_device_token("fixture tablet"))
        assert second is not None
        devices.set_push_token(second, DEVICE_B, "production")
    schedules = ScheduleStore(settings.database_path)
    sender = RecordingSender(delivery)
    watchers = RunWatchers()
    notifier = PushNotifier(sender, devices, schedules, APPROVAL_SECONDS, watchers)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
    broker.notify = notifier
    launcher = RunLauncher(
        settings,
        FinishingProvider(event),
        desktop_ready,
        RunToolAccess(MCP_URL, RunTokens()),
        broker,
        RUN_LIMITS,
        lambda: DUE,
        None,
        disabled_keep_awake(),
    )
    return PushFixture(
        settings, devices, schedules, sender, notifier, broker, launcher, device_id, watchers
    )


def last_run_id(settings: Settings) -> str:
    with connect(settings.database_path) as db:
        row = db.execute("SELECT id FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
    return cast(str, row[0])


async def wait_sends(sender: RecordingSender, count: int) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while len(sender.sent) < count:
            await asyncio.sleep(0.01)


async def settle(fixture: PushFixture) -> None:
    """Wait for the run tasks, which push after the run is stored, then their pushes."""
    await drain(set(fixture.launcher.tasks))
    await fixture.notifier.wait_idle()


async def wait_finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


def alert(payload: JsonObject) -> JsonObject:
    aps = cast(JsonObject, payload["aps"])
    return cast(JsonObject, aps["alert"])


def queue(fixture: PushFixture) -> str:
    """Create a due schedule, launch its run and return the run id."""
    schedule = fixture.schedules.create(
        ScheduleSpec(prompt=PROMPT, kind="once", run_at=DUE, approval_mode="full_auto"), NOW
    )
    fixture.launcher.scheduled(DueSlot(schedule, DUE))
    return last_run_id(fixture.settings)


def newest_run_id(settings: Settings) -> str | None:
    """The id of the most recently created run, or None before the first."""
    with connect(settings.database_path) as db:
        row = db.execute("SELECT id FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
    return None if row is None else cast(str, row[0])


async def wait_new_run(settings: Settings, previous: str | None) -> str:
    """Wait until a run other than ``previous`` is the newest and return its id."""
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while (run_id := newest_run_id(settings)) is None or run_id == previous:
            await asyncio.sleep(0.01)
    return run_id


async def launch_slot(fixture: PushFixture, schedule_id: str, slot: datetime) -> Run:
    """Fire one slot of an existing schedule and wait for its run to end.

    The slot may wait in the scheduled queue until the schedule's previous
    run is released, so its run can appear after this call returns; wait
    for that new run, or the previous (already ended) one is mistaken for it.
    """
    schedule = fixture.schedules.get(schedule_id)
    assert schedule is not None
    previous = newest_run_id(fixture.settings)
    fixture.launcher.scheduled(DueSlot(schedule, slot))
    run_id = await wait_new_run(fixture.settings, previous)
    run = await wait_finished(fixture.settings, run_id)
    await settle(fixture)
    return run
