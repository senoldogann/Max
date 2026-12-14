"""Task 333: resume a cut-off run; retry a cut-off schedule once.

A run cut off mid-flight (restart, provider error, timeout) can be resumed
by the owner through ``POST /v1/runs/{id}/resume``; a scheduled run cut off
with no outward call retries itself once after the retry delay, and never
when an outward call may already have happened.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.agent.resume_note import resume_note, summarize_cut_off
from maxd.api import create_app
from maxd.api.run_launch import RunLauncher
from maxd.api.run_limits import RunLimits
from maxd.api.scheduled_retry import ScheduledRetry
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    McpConnection,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import claim_scheduled_retry
from support.virtual_clock import run_on_virtual_clock
from support.waits import HANG_GUARD_SECONDS

_NOW = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
_DUE = datetime(2026, 12, 13, 9, 5, tzinfo=UTC)


class TurnProvider:
    """Replays scripted turns, capturing what each call received."""

    def __init__(self, turns: list[list[StreamEvent] | None]) -> None:
        self.turns = turns
        self.calls: list[tuple[list[ChatMessage], str]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.calls.append((list(messages), system_prompt))
        turn = self.turns.pop(0) if self.turns else [TextDelta("extra"), Done()]
        if turn is None:  # hang until the run is cancelled
            await asyncio.Event().wait()
            return
        for event in turn:
            yield event


def _wait_for(predicate: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + HANG_GUARD_SECONDS
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.01)


def _headers(token: str) -> dict[str, str]:
    return {"X-Max-API": "3", "Authorization": f"Bearer {token}"}


def test_crash_mid_run_then_resume(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    # The reply hangs mid-run; the steps it had taken are recorded below.
    hanging = TurnProvider([None])
    store = RunStore(settings.database_path)
    app = create_app(settings, hanging)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    with cast(httpx.Client, TestClient(app, headers=_headers(token))) as client:
        conversation_id = client.post("/v1/conversations", json={}).json()["id"]
        posted = client.post(
            f"/v1/conversations/{conversation_id}/messages",
            json={"text": "send the report"},
        )
        assert posted.status_code == 201
        run_id = posted.json()["run_id"]
        # The provider is mid-run; record the steps it had taken, then the
        # server stops (the crash): shutdown cancels the run.
        _wait_for(lambda: bool(hanging.calls), "provider start")
        store.append_event(run_id, ToolCall("1", "browser_look"))
        store.append_event(run_id, ToolCall("2", "desktop_act", '{"steps": [{"action": "click"}]}'))
    # The crash left the run in flight; the restart's recovery ends it.
    crashed = store.get_run(run_id)
    assert crashed is not None and crashed.status == "running"

    resumed_provider = TurnProvider([[TextDelta("Sent and verified."), Done()]])
    restarted = create_app(settings, resumed_provider)
    cut_off = store.get_run(run_id)
    assert cut_off is not None and cut_off.status == "error"
    assert store.terminal_error(run_id) == Error("interrupted", INTERRUPTED_MESSAGE)
    with cast(httpx.Client, TestClient(restarted, headers=_headers(token))) as client:
        messages = client.get(f"/v1/conversations/{conversation_id}/messages").json()
        assert messages[0]["failure"]["can_resume"] is True
        activity = client.get("/v1/activity", params={"limit": 10}).json()
        row = next(item for item in activity if item["id"] == run_id)
        assert row["can_resume"] is True

        resumed = client.post(f"/v1/runs/{run_id}/resume")
        assert resumed.status_code == 201
        new_run_id = resumed.json()["run_id"]
        assert new_run_id != run_id
        _wait_for(lambda: (store.get_run(new_run_id) or cut_off).status == "done", "resume finish")

        # The briefing reached the provider as a system note, and the
        # history still ends with the owner's original prompt.
        history, system = resumed_provider.calls[0]
        assert history[-1].role == "user"
        assert "send the report" in history[-1].text
        assert "browser_look" in system
        assert "Cut off during: desktop_act" in system
        assert "may already have happened" in system

        messages = client.get(f"/v1/conversations/{conversation_id}/messages").json()
        assert [message["role"] for message in messages] == ["user", "assistant"]
        assert messages[0]["failure"] is None
        assert messages[1]["text"] == "Sent and verified."

        # Once only: the original cannot be resumed again.
        assert client.post(f"/v1/runs/{run_id}/resume").status_code == 409
        activity = client.get("/v1/activity", params={"limit": 10}).json()
        row = next(item for item in activity if item["id"] == run_id)
        assert row["can_resume"] is False
        assert client.post("/v1/runs/nope/resume").status_code == 404


def test_owner_stopped_run_is_not_resumable(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = TurnProvider([None])
    app = create_app(settings, provider)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    with cast(httpx.Client, TestClient(app, headers=_headers(token))) as client:
        conversation_id = client.post("/v1/conversations", json={}).json()["id"]
        run_id = client.post(
            f"/v1/conversations/{conversation_id}/messages", json={"text": "hi"}
        ).json()["run_id"]
        _wait_for(lambda: bool(provider.calls), "provider start")
        assert client.post(f"/v1/runs/{run_id}/stop").status_code == 204
        messages = client.get(f"/v1/conversations/{conversation_id}/messages").json()
        assert messages[0]["failure"]["can_resume"] is False
        assert client.post(f"/v1/runs/{run_id}/resume").status_code == 409


def _limits(retry_seconds: float) -> RunLimits:
    return RunLimits(
        chat_seconds=60,
        scheduled_seconds=60,
        tidy_seconds=60,
        text_job_seconds=60,
        scheduled_concurrency=2,
        advance_retry_seconds=(0.0, 0.0, 0.0),
        scheduled_retry_seconds=retry_seconds,
    )


def _launcher(settings: Settings, provider: TurnProvider, retry_seconds: float) -> RunLauncher:
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
    return RunLauncher(
        settings,
        provider,
        lambda: None,
        None,
        broker,
        _limits(retry_seconds),
        SystemClock().now,
        None,
        disabled_keep_awake(),
    )


def _runs(settings: Settings) -> list[tuple[str, str, str | None]]:
    with connect(settings.database_path) as db:
        rows = db.execute("SELECT id, status, schedule_id FROM runs ORDER BY rowid").fetchall()
    return [(row[0], row[1], row[2]) for row in rows]


async def _wait_idle(launcher: RunLauncher) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while launcher.tasks:
            await asyncio.sleep(0.01)


def _scheduled_cut_off(
    settings: Settings, provider: TurnProvider, first_turn: list[StreamEvent]
) -> RunLauncher:
    provider.turns.insert(0, first_turn)
    launcher = _launcher(settings, provider, retry_seconds=0.01)
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Check the inbox", kind="once", run_at=_DUE), _NOW
    )
    launcher.scheduled(DueSlot(schedule, _DUE))
    return launcher


def test_scheduled_retry_after_provider_error_without_outward_calls(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = TurnProvider([[TextDelta("Inbox checked."), Done()]])
        launcher = _scheduled_cut_off(
            settings,
            provider,
            [ToolCall("1", "browser_look"), Error("transient", "provider failed")],
        )
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while len(_runs(settings)) < 2 or _runs(settings)[1][1] != "done":
                await asyncio.sleep(0.01)
        await _wait_idle(launcher)
        runs = _runs(settings)
        assert [status for _, status, _ in runs] == ["error", "done"]
        assert runs[0][2] is not None and runs[0][2] == runs[1][2]
        # The retry was briefed and recorded once.
        assert "browser_look" in provider.calls[1][1]
        assert "No outward action" in provider.calls[1][1]
        with connect(settings.database_path) as db:
            claims = db.execute(
                "SELECT original_run_id, new_run_id, kind FROM run_resumes"
            ).fetchall()
        assert claims == [(runs[0][0], runs[1][0], "scheduled_retry")]
        await launcher.close()

    asyncio.run(scenario())


def test_no_scheduled_retry_after_an_outward_call(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = TurnProvider([])
        launcher = _scheduled_cut_off(
            settings,
            provider,
            [ToolCall("1", "desktop_act", '{"steps": []}'), Error("transient", "provider failed")],
        )
        await _wait_idle(launcher)
        # The claim decision happens in the run's done callback, so an idle
        # launcher means it has been made: no claim, no second run.
        assert len(_runs(settings)) == 1
        with connect(settings.database_path) as db:
            assert db.execute("SELECT count(*) FROM run_resumes").fetchone()[0] == 0
        await launcher.close()

    asyncio.run(scenario())


def test_scheduled_retry_happens_once_only(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = TurnProvider([[Error("transient", "provider failed again")]])
        launcher = _scheduled_cut_off(settings, provider, [Error("transient", "provider failed")])
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while len(_runs(settings)) < 2:
                await asyncio.sleep(0.01)
        await _wait_idle(launcher)
        assert [status for _, status, _ in _runs(settings)] == ["error", "error"]
        await launcher.close()

    asyncio.run(scenario())


def test_pending_scheduled_retry_survives_a_restart(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
        RunStore(settings.database_path).initialize()
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(prompt="Check the inbox", kind="once", run_at=_DUE), _NOW
        )
        record = enqueue(
            settings.database_path,
            MessageRun(
                None,
                schedule.prompt,
                schedule.provider,
                schedule.approval_mode,
                DueSlot(schedule, _DUE),
            ),
        )
        assert record is not None
        store = RunStore(settings.database_path)
        store.append_event(record.id, ToolCall("1", "goal_list"))
        store.interrupt_run(record.id, INTERRUPTED_MESSAGE)
        note = resume_note(
            summarize_cut_off(
                [ToolCall("1", "goal_list"), Error("interrupted", INTERRUPTED_MESSAGE)]
            )
        )
        due = datetime.now(UTC) - timedelta(seconds=1)
        assert claim_scheduled_retry(settings.database_path, record.id, note, due)

        provider = TurnProvider([[TextDelta("Checked after restart."), Done()]])
        launcher = _launcher(settings, provider, retry_seconds=15)
        launcher.resume_queue()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while len(_runs(settings)) < 2 or _runs(settings)[1][1] != "done":
                await asyncio.sleep(0.01)
        await launcher.close()

    asyncio.run(scenario())


def test_scheduled_retry_waits_the_full_delay_on_the_virtual_clock(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Check the inbox", kind="once", run_at=_DUE), _NOW
    )
    record = enqueue(
        settings.database_path,
        MessageRun(
            None,
            schedule.prompt,
            schedule.provider,
            schedule.approval_mode,
            DueSlot(schedule, _DUE),
        ),
    )
    assert record is not None
    RunStore(settings.database_path).interrupt_run(record.id, INTERRUPTED_MESSAGE)

    fired_at: list[float] = []

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        retry = ScheduledRetry(
            settings.database_path,
            provider=settings.provider,
            delay_seconds=15.0,
            scheduled_limit=2,
            advance=lambda conversation_id: fired_at.append(loop.time()),
            paused=lambda: False,
            now=lambda: _NOW + timedelta(seconds=loop.time()),
        )
        retry.startup()
        await asyncio.sleep(60)
        retry.close()

    run_on_virtual_clock(scenario())
    assert fired_at == [15.0]
