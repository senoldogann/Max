"""A no-progress stop ends the run at once (task 370, task 339 follow-up):
the provider repeats a failing call, then hangs, so only the stop path
ends the run, closes the stream and writes the one terminal event."""

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.progress_watch import observed_result
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api import run_launch
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RunLimits
from maxd.api.run_progress_stop import NoProgressStop
from maxd.api.run_shutdown import LauncherWork, wind_down
from maxd.api.run_watchdogs import RunWatchdogs
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.model_choice import ModelChoice
from maxd.notify.notifier import drain
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from support.push_fixture import (
    DUE,
    NOW,
    PROMPT,
    PushFixture,
    alert,
    alerts,
    build,
    last_run_id,
    wait_finished,
    wait_sends,
)
from support.waits import HANG_GUARD_SECONDS

_LIMITS = RunLimits(
    chat_seconds=3600,
    scheduled_seconds=3600,
    tidy_seconds=3600,
    text_job_seconds=3600,
    scheduled_concurrency=2,
    advance_retry_seconds=(0.0, 0.0, 0.0),
)


class _RepeatingThenSilentProvider:
    """Calls the same failing tool five times, then hangs with no event."""

    def __init__(self, tokens: RunTokens) -> None:
        self.tokens = tokens
        self.executions = 0
        self.closed = False

    async def _fail(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        self.executions += 1
        return ToolResult("no such element", True)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        del messages, system_prompt, choice
        assert mcp is not None
        run = self.tokens.resolve(mcp.token)
        assert run is not None
        spec = ToolSpec("fixture_click", "Click a fixture element.", {"type": "object"})
        registry = ToolRegistry(((spec, self._fail),))
        try:
            for _ in range(5):
                result = await registry.call(run, "fixture_click", {"ref": "e1"})
                observed_result(run, "fixture_click", {"ref": "e1"}, result, False)
            await asyncio.Event().wait()
            yield Done()
        finally:
            self.closed = True


def _launcher(
    settings: Settings,
    provider: _RepeatingThenSilentProvider,
    tokens: RunTokens,
    broker: ApprovalBroker,
) -> RunLauncher:
    access = RunToolAccess("http://127.0.0.1:1/mcp", tokens)
    return RunLauncher(
        settings,
        provider,
        lambda: None,
        access,
        broker,
        _LIMITS,
        lambda: DUE,
        None,
        disabled_keep_awake(),
    )


async def _finish(launcher: RunLauncher, fixture: PushFixture, run_id: str) -> str:
    assert (await wait_finished(fixture.settings, run_id)).status == "error"
    await wait_sends(fixture.sender, 1)
    await drain(set(launcher.tasks))
    await fixture.notifier.wait_idle()
    await launcher.close()
    return run_id


def _assert_ended(
    fixture: PushFixture, provider: _RepeatingThenSilentProvider, run_id: str
) -> JsonObject:
    assert provider.executions == 5 and provider.closed
    events = RunStore(fixture.settings.database_path).list_events(run_id, 0)
    [terminal] = [cast(dict[str, object], e.data) for e in events if e.type == "error"]
    assert terminal["code"] == "no_progress" and "fixture_click" in str(terminal["message"])
    [(_, _, _, payload)] = alerts(fixture.sender.sent)
    return payload


def test_a_no_progress_stop_ends_a_silent_chat_run_at_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
    tokens = RunTokens()
    provider = _RepeatingThenSilentProvider(tokens)

    async def scenario() -> str:
        launcher = _launcher(fixture.settings, provider, tokens, fixture.broker)
        chat = ConversationStore(fixture.settings.database_path).create_conversation("chat")
        run_id = launcher.interactive(chat.id, "click it", None, ())
        assert run_id is not None
        return await _finish(launcher, fixture, run_id)

    with caplog.at_level("WARNING"):
        run_id = asyncio.run(scenario())
    payload = _assert_ended(fixture, provider, run_id)
    [stop] = [row for row in caplog.records if row.message == "run_stopped_no_progress"]
    assert getattr(stop, "run_id", None) == run_id
    assert payload["kind"] == "run_finished"
    assert alert(payload) == {
        "body-loc-key": "Stopped: Max kept repeating the same step without getting further."
    }
    assert "fixture_click" not in json.dumps(payload)


def test_a_no_progress_stop_counts_and_pushes_a_scheduled_run(tmp_path: Path) -> None:
    fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
    tokens = RunTokens()
    provider = _RepeatingThenSilentProvider(tokens)

    async def scenario() -> str:
        launcher = _launcher(fixture.settings, provider, tokens, fixture.broker)
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=PROMPT, kind="once", run_at=DUE, approval_mode="full_auto"),
            NOW,
        )
        launcher.scheduled(DueSlot(schedule, DUE))
        run_id = last_run_id(fixture.settings)
        return await _finish(launcher, fixture, run_id)

    run_id = asyncio.run(scenario())
    payload = _assert_ended(fixture, provider, run_id)
    [schedule] = fixture.schedules.list(None)
    assert schedule.consecutive_failures == 1
    assert payload["kind"] == "run_failed"
    assert alert(payload)["body-loc-key"] == "This scheduled run failed."


def test_close_drains_a_finished_progress_stop_before_its_callback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 714: a finished progress stop is still registered when close starts."""
    fixture = build(Settings(data_dir=tmp_path), Done(), "sent", tokens=1)
    tokens = RunTokens()
    provider = _RepeatingThenSilentProvider(tokens)

    async def scenario() -> str:
        launcher = _launcher(fixture.settings, provider, tokens, fixture.broker)
        stop_returning = asyncio.Event()
        # Observe return from the real stop task before its done callback.
        end_and_push = NoProgressStop._end_and_push  # pyright: ignore[reportPrivateUsage]
        watchdogs_active = RunWatchdogs.active
        passes = 0

        async def signal_before_done_callback(
            stop: NoProgressStop, run_id: str, owner_visible: bool, reason: str
        ) -> None:
            await end_and_push(stop, run_id, owner_visible, reason)
            # Wake the closing task before the event loop schedules _done.
            stop_returning.set()

        def guard_against_spin(watchdogs: RunWatchdogs) -> tuple[asyncio.Task[None], ...]:
            nonlocal passes
            passes += 1
            assert passes <= 3, "shutdown spun on the completed progress stop"
            return watchdogs_active(watchdogs)

        async def verify_work_and_drain(work: LauncherWork) -> None:
            [finished_stop] = work.progress_stops.tasks
            assert finished_stop.done()
            assert not work.run_tasks and not work.stop_alls
            assert not work.stopper.active() and not watchdogs_active(work.watchdogs)

            await wind_down(work)

            assert not work.progress_stops.tasks
            assert work.progress_stops.closed

        monkeypatch.setattr(NoProgressStop, "_end_and_push", signal_before_done_callback)
        monkeypatch.setattr(run_launch, "wind_down", verify_work_and_drain)
        monkeypatch.setattr(RunWatchdogs, "active", guard_against_spin)
        schedule = fixture.schedules.create(
            ScheduleSpec(prompt=PROMPT, kind="once", run_at=DUE, approval_mode="full_auto"),
            NOW,
        )
        launcher.scheduled(DueSlot(schedule, DUE))
        run_id = last_run_id(fixture.settings)
        await asyncio.wait_for(stop_returning.wait(), HANG_GUARD_SECONDS)
        await launcher.close()
        await fixture.notifier.wait_idle()
        return run_id

    run_id = asyncio.run(scenario())
    assert _assert_ended(fixture, provider, run_id)["kind"] == "run_failed"
    assert RunStore(fixture.settings.database_path).terminal_error(run_id) is not None
