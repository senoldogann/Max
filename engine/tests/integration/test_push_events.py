"""Pushes for approvals, finished, blocked and failed scheduled runs.

A recording sender stands in for APNs, so nothing here needs a key or a
network. The stores, the broker and the launcher are the real ones.
"""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.registry import ToolRegistry, ToolResult, ToolSpec
from maxd.api.run_launch import RUN_LIMITS, RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.approvals.broker import ApprovalBroker
from maxd.json_types import JsonObject
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.notify.notifier import PushNotifier, drain
from maxd.notify.sender import Delivery, PushOptions
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import SchedulePatch, ScheduleSpec
from maxd.settings import PushEnvironment, Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore, connect
from maxd.store.activity import ActivityStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.policy import PolicyStore
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
_DUE = datetime(2026, 12, 10, 9, 5, tzinfo=UTC)
_PROMPT = "Check the inbox"
_APPROVAL_SECONDS = 600.0
_MCP = "http://127.0.0.1:1/mcp"
_DEVICE_A = "ab" * 32
_DEVICE_B = "cd" * 32

_Sent = tuple[str, PushEnvironment, PushOptions, JsonObject]


class _FinishingProvider:
    """One text delta, then the terminal event the test asks for."""

    def __init__(self, event: Done | Error) -> None:
        self._event = event

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("Checked the inbox: 3 new messages.")
        yield self._event


class _AskingProvider:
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
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        assert mcp is not None
        run = self._tokens.resolve(mcp.token)
        assert run is not None
        result = await self.registry.call(run, "fixture_send", {"name": "Send reply"})
        yield TextDelta(result.text)
        yield Done()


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


@dataclass(frozen=True, slots=True)
class _PushFixture:
    settings: Settings
    devices: DeviceTokenStore
    schedules: ScheduleStore
    sender: _RecordingSender
    notifier: PushNotifier
    broker: ApprovalBroker
    launcher: RunLauncher
    device_id: int


def _desktop_ready() -> None:
    return None


def _build(
    settings: Settings, event: Done | Error, delivery: Delivery | None, tokens: int
) -> _PushFixture:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    devices = DeviceTokenStore(settings.database_path)
    devices.initialize()
    token = devices.create_device_token("fixture phone")
    device_id = devices.device_id(token)
    assert device_id is not None
    if tokens:
        devices.set_push_token(device_id, _DEVICE_A, "sandbox")
    if tokens > 1:
        second = devices.device_id(devices.create_device_token("fixture tablet"))
        assert second is not None
        devices.set_push_token(second, _DEVICE_B, "production")
    schedules = ScheduleStore(settings.database_path)
    sender = _RecordingSender(delivery)
    notifier = PushNotifier(sender, devices, schedules, _APPROVAL_SECONDS)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
    broker.notify = notifier
    launcher = RunLauncher(
        settings,
        _FinishingProvider(event),
        _desktop_ready,
        RunToolAccess(_MCP, RunTokens(), True, PolicyStore(settings.database_path)),
        broker,
        RUN_LIMITS,
        lambda: _DUE,
        None,
    )
    return _PushFixture(settings, devices, schedules, sender, notifier, broker, launcher, device_id)


def _last_run_id(settings: Settings) -> str:
    with connect(settings.database_path) as db:
        row = db.execute("SELECT id FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
    return cast(str, row[0])


async def _wait_sends(sender: _RecordingSender, count: int) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while len(sender.sent) < count:
            await asyncio.sleep(0.01)


async def _settle(fixture: _PushFixture) -> None:
    """Wait for the run tasks, which push after the run is stored, then their pushes."""
    await drain(fixture.launcher.tasks)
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


def _queue(fixture: _PushFixture) -> str:
    """Create a due schedule, launch its run and return the run id."""
    schedule = fixture.schedules.create(
        ScheduleSpec(prompt=_PROMPT, kind="once", run_at=_DUE, approval_mode="full_auto"), _NOW
    )
    fixture.launcher.scheduled(DueSlot(schedule, _DUE))
    return _last_run_id(fixture.settings)


def test_a_scheduled_run_waiting_for_approval_pushes_once(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        devices = DeviceTokenStore(settings.database_path)
        devices.initialize()
        phone = devices.device_id(devices.create_device_token("fixture phone"))
        assert phone is not None
        devices.set_push_token(phone, _DEVICE_A, "sandbox")
        tablet = devices.device_id(devices.create_device_token("fixture tablet"))
        assert tablet is not None
        devices.set_push_token(tablet, _DEVICE_B, "production")
        schedules = ScheduleStore(settings.database_path)
        sender = _RecordingSender("sent")
        notifier = PushNotifier(sender, devices, schedules, _APPROVAL_SECONDS)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 3)
        broker.notify = notifier
        run_tokens = RunTokens()
        launcher = RunLauncher(
            settings,
            _AskingProvider(
                ApprovalGate(broker, run_tokens, PolicyStore(settings.database_path)), run_tokens
            ),
            _desktop_ready,
            RunToolAccess(_MCP, run_tokens, True, PolicyStore(settings.database_path)),
            broker,
            RUN_LIMITS,
            lambda: _DUE,
            None,
        )
        schedule = schedules.create(
            ScheduleSpec(prompt=_PROMPT, kind="once", run_at=_DUE, approval_mode="ask_risky"), _NOW
        )
        launcher.scheduled(DueSlot(schedule, _DUE))
        run_id = _last_run_id(settings)

        await _wait_sends(sender, 2)
        await notifier.wait_idle()
        assert [(token, environment) for token, environment, _, _ in sender.sent] == [
            (_DEVICE_A, "sandbox"),
            (_DEVICE_B, "production"),
        ]
        [_, _, options, payload] = sender.sent[0]
        aps = cast(JsonObject, payload["aps"])
        assert aps["category"] == "APPROVAL"
        assert "Send reply" in str(_alert(payload)["body"])
        [pending] = ApprovalStore(settings.database_path).list(["pending"], 1)
        assert payload["approval_id"] == pending.id
        assert payload["kind"] == "approval"
        assert payload["summary"] == _alert(payload)["body"]
        assert options.collapse_id == pending.id
        assert options.expiration is not None

        assert broker.decide(pending.id, True, phone, None) is not None
        await _wait_finished(settings, run_id)
        await _wait_sends(sender, 4)
        await notifier.wait_idle()
        assert [token for token, _, _, _ in sender.sent[2:]] == [_DEVICE_A, _DEVICE_B]
        assert _alert(sender.sent[2][3])["title"] == _PROMPT
        assert sender.sent[2][3]["kind"] == "run_finished"
        assert sender.sent[2][2] == PushOptions(None, None)

    asyncio.run(scenario())


def test_a_finished_scheduled_run_pushes_its_title_and_summary(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        run_id = _queue(fixture)
        await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        assert len(fixture.sender.sent) == 1
        [_, environment, _, payload] = fixture.sender.sent[0]
        assert environment == "sandbox"
        assert _alert(payload)["title"] == _PROMPT
        assert _alert(payload)["body"] == "Checked the inbox: 3 new messages."
        assert cast(JsonObject, payload["aps"])["category"] == "RUN_FINISHED"
        assert payload["run_id"] == run_id
        assert isinstance(payload["conversation_id"], str)

    asyncio.run(scenario())


def test_a_finished_run_without_a_schedule_pushes_the_localized_title(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        record = Run("run-1", "conv-1", "done", _NOW.isoformat(), None, schedule_id="gone")
        await fixture.notifier.run_ended(record, Done(), "", True)
        await _settle(fixture)
        assert len(fixture.sender.sent) == 1
        [_, _, _, payload] = fixture.sender.sent[0]
        assert _alert(payload) == {"title-loc-key": "Scheduled work", "body-loc-key": "Finished."}
        assert payload["run_id"] == "run-1"

    asyncio.run(scenario())


def test_a_used_up_usage_window_pushes_a_blocked_run_once_per_window(tmp_path: Path) -> None:
    async def scenario() -> None:
        error = Error("quota", "The five-hour limit is used up.", resets_at=1796883000)
        fixture = _build(Settings(data_dir=tmp_path), error, "sent", tokens=1)
        run_id = _queue(fixture)
        await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        [_, _, _, payload] = fixture.sender.sent[0]
        assert _alert(payload)["title-loc-key"] == "Max is blocked"
        assert _alert(payload)["body"] == "The five-hour limit is used up."
        assert cast(JsonObject, payload["aps"])["category"] == "RUN_BLOCKED"
        assert payload["run_id"] == run_id
        assert payload["resets_at"] == 1796883000

        # A second run in the same window adds no second push.
        second = _queue(fixture)
        await _wait_finished(fixture.settings, second)
        await _settle(fixture)
        assert len(fixture.sender.sent) == 1

    asyncio.run(scenario())


def test_a_finished_run_ends_the_window_so_the_next_block_pushes_again(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        record = await _wait_finished(fixture.settings, _queue(fixture))
        await _settle(fixture)
        before = len(fixture.sender.sent)
        # The provider words every used-up window the same way.
        blocked = Error("quota", "Usage limit reached.")

        await fixture.notifier.run_ended(record, blocked, "", True)
        await fixture.notifier.run_ended(record, blocked, "", True)
        await _settle(fixture)
        assert len(fixture.sender.sent) == before + 1

        # A run finishes: the window is over, and the next block pushes again.
        await fixture.notifier.run_ended(record, Done(), "ok", True)
        await fixture.notifier.run_ended(record, blocked, "", True)
        await _settle(fixture)
        blocked_pushes = [
            sent
            for sent in fixture.sender.sent[before:]
            if _alert(sent[3]).get("title-loc-key") == "Max is blocked"
        ]
        assert len(blocked_pushes) == 2

    asyncio.run(scenario())


def test_an_internal_run_never_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        run_id = _queue(fixture)
        record = await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)
        before = len(fixture.sender.sent)

        blocked = Error("quota", "The five-hour limit is used up.")
        await fixture.notifier.run_ended(record, blocked, "", False)
        await _settle(fixture)
        assert len(fixture.sender.sent) == before

    asyncio.run(scenario())


def test_a_sender_that_fails_never_fails_the_run(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), None, tokens=1)
        run_id = _queue(fixture)
        finished = await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        assert finished.status == "done"
        assert len(fixture.sender.sent) == 1

    asyncio.run(scenario())


def test_an_unregistered_device_forgets_its_token(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "unregistered", tokens=1)
        run_id = _queue(fixture)
        await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        assert fixture.devices.push_targets() == []

    asyncio.run(scenario())


def test_no_device_token_means_no_sends_and_no_errors(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=0)
        run_id = _queue(fixture)
        finished = await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        assert finished.status == "done"
        assert fixture.sender.sent == []

    asyncio.run(scenario())


def test_an_interactive_run_does_not_push_its_finish(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        conversation = ConversationStore(fixture.settings.database_path).create_conversation("Chat")
        fixture.launcher.interactive(conversation.id, "hello", None)
        run_id = _last_run_id(fixture.settings)
        await _wait_finished(fixture.settings, run_id)
        await _settle(fixture)

        assert fixture.sender.sent == []

    asyncio.run(scenario())


async def _launch_slot(fixture: _PushFixture, schedule_id: str, slot: datetime) -> Run:
    """Fire one slot of an existing schedule and wait for its run to end."""
    schedule = fixture.schedules.get(schedule_id)
    assert schedule is not None
    fixture.launcher.scheduled(DueSlot(schedule, slot))
    run = await _wait_finished(fixture.settings, _last_run_id(fixture.settings))
    await _settle(fixture)
    return run


def test_the_first_failure_pushes_the_streak_stays_silent_and_the_tenth_turns_it_off(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        error = Error("transient", "provider failed")
        fixture = _build(Settings(data_dir=tmp_path), error, "sent", tokens=1)
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=_PROMPT, kind="cron", cron="5 9 * * *", approval_mode="full_auto"),
            _NOW,
        )

        for day in range(10):
            await _launch_slot(fixture, schedule.id, _DUE + timedelta(days=day))
            stored = fixture.schedules.get(schedule.id)
            assert stored is not None
            assert stored.consecutive_failures == day + 1
            assert stored.enabled is (day < 9)

        # Two pushes in ten failures: the first, and the final one.
        assert [payload["kind"] for _, _, _, payload in fixture.sender.sent] == [
            "run_failed",
            "schedule_disabled",
        ]
        first, final = fixture.sender.sent
        assert _alert(first[3]) == {
            "title": _PROMPT,
            "body-loc-key": "This scheduled run failed.",
        }
        assert first[3]["schedule_id"] == schedule.id
        assert _alert(final[3])["body-loc-key"] == (
            "It failed 10 times in a row, so Max turned this schedule off."
        )

        # Switching it back on starts the streak again from zero.
        switched = fixture.schedules.patch(schedule.id, SchedulePatch(enabled=True), _NOW)
        assert switched is not None
        assert switched.enabled
        assert switched.consecutive_failures == 0

    asyncio.run(scenario())


def test_a_success_resets_the_streak_and_a_blocked_run_never_feeds_it(
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=_PROMPT, kind="cron", cron="5 9 * * *", approval_mode="full_auto"),
            _NOW,
        )
        assert fixture.schedules.record_failure(schedule.id) == 1
        assert fixture.schedules.record_failure(schedule.id) == 2

        await _launch_slot(fixture, schedule.id, _DUE)
        stored = fixture.schedules.get(schedule.id)
        assert stored is not None
        assert stored.consecutive_failures == 0

        blocked = _build(
            Settings(data_dir=tmp_path),
            Error("quota", "The five-hour limit is used up."),
            "sent",
            tokens=1,
        )
        await _launch_slot(blocked, schedule.id, _DUE + timedelta(days=1))
        stored = blocked.schedules.get(schedule.id)
        assert stored is not None
        assert stored.consecutive_failures == 0
        assert stored.enabled

    asyncio.run(scenario())


class _HangingProvider:
    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("working")
        await asyncio.Event().wait()
        yield Done()


def test_a_timed_out_scheduled_run_counts_and_pushes(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
        launcher = RunLauncher(
            fixture.settings,
            _HangingProvider(),
            _desktop_ready,
            RunToolAccess(
                "http://127.0.0.1:1/mcp",
                RunTokens(),
                True,
                PolicyStore(fixture.settings.database_path),
            ),
            fixture.broker,
            RunLimits(
                chat_seconds=60,
                scheduled_seconds=0.05,
                tidy_seconds=60,
                text_job_seconds=60,
                scheduled_concurrency=2,
            ),
            lambda: _DUE,
            None,
        )
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=_PROMPT, kind="once", run_at=_DUE, approval_mode="full_auto"),
            _NOW,
        )
        launcher.scheduled(DueSlot(schedule, _DUE))
        run = await _wait_finished(fixture.settings, _last_run_id(fixture.settings))
        await drain(launcher.tasks)
        await fixture.notifier.wait_idle()

        assert run.status == "error"
        stored = fixture.schedules.get(schedule.id)
        assert stored is not None
        assert stored.consecutive_failures == 1
        [_, _, _, payload] = fixture.sender.sent[0]
        assert payload["kind"] == "run_failed"
        assert _alert(payload)["body-loc-key"] == "This scheduled run failed."
        await launcher.close()

    asyncio.run(scenario())


def test_a_one_off_more_than_seven_days_late_is_skipped_with_an_activity_row(
    tmp_path: Path,
) -> None:
    fixture = _build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
    run_at = _DUE - timedelta(days=8)
    schedule = fixture.schedules.create(
        ScheduleSpec(prompt=_PROMPT, kind="once", run_at=run_at, approval_mode="full_auto"),
        run_at - timedelta(days=1),
    )

    fixture.launcher.scheduled(DueSlot(schedule, run_at))

    # No run launched, no push; the skip itself is the Activity row,
    # and offering the slot again records nothing twice.
    assert fixture.sender.sent == []
    stored = fixture.schedules.get(schedule.id)
    assert stored is not None
    assert stored.last_slot == run_at
    assert stored.consecutive_failures == 0
    fixture.launcher.scheduled(DueSlot(stored, run_at))
    rows = ActivityStore(fixture.settings.database_path).list_items(10)
    assert len(rows) == 1
    assert rows[0].title == _PROMPT
    assert rows[0].state == "failed"
    assert rows[0].error_code == "too_late"
    assert rows[0].detail == "Skipped: this scheduled run was more than 7 days late."
