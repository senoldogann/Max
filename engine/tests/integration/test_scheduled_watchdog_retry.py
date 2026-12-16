"""Task 721: a watchdog timeout must claim its scheduled retry without a restart."""

import asyncio
import threading
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from maxd.api import scheduled_retry
from maxd.api.run_launch import RunLauncher
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.providers.base import ToolCall
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from maxd.store.run_resume import PendingRetry, pending_retries, resume_origins
from support.run_lifecycle import only_run_id
from support.run_resume import runs_of
from support.run_stop import (
    HeldProvider,
    TryEndGate,
    WatchdogGate,
    entered,
    run_events,
    stop_limits,
    stop_settings,
)
from support.scheduler_fixture import FakeClock, wait_runs_ended
from support.waits import HANG_GUARD_SECONDS

_PROMPT = "Check the inbox"
_LIMIT = 0.53125  # Distinguish the watchdog sleep from all other waits.


def _start(settings: Settings, provider: HeldProvider, clock: FakeClock) -> tuple[RunLauncher, str]:
    launcher = RunLauncher(
        settings,
        provider,
        lambda: None,
        None,
        ApprovalBroker(ApprovalStore(settings.database_path), 60),
        stop_limits(60, _LIMIT),
        clock.now,
        None,
        disabled_keep_awake(),
    )
    due = clock.now()
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt=_PROMPT, kind="once", run_at=due), due - timedelta(minutes=5)
    )
    launcher.scheduled(DueSlot(schedule, due))
    return launcher, only_run_id(settings)


def _observe_claims(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record actual writes; the watchdog must not wait on SQLite on the loop."""
    claims: list[str] = []
    loop_thread = threading.get_ident()
    original = scheduled_retry.claim_scheduled_retry

    def observe(path: Path, run_id: str, note: str, due_at: datetime) -> bool:
        assert threading.get_ident() != loop_thread
        claims.append(run_id)
        return original(path, run_id, note, due_at)

    monkeypatch.setattr(scheduled_retry, "claim_scheduled_retry", observe)
    return claims


async def _timeout(
    launcher: RunLauncher, run_id: str, watchdog: WatchdogGate, terminal: TryEndGate
) -> None:
    watchdog.release.set()
    await terminal.wait_entered()
    watchdog.release.clear()
    # The run task has ended, but the watchdog has not yet written its terminal event.
    assert not launcher.is_active(run_id)
    assert pending_retries(launcher.settings.database_path) == []
    # Join the watchdog's finalization so the assertions below cannot race its bookkeeping.
    joined = asyncio.create_task(launcher.stop(run_id))
    await entered()
    terminal.release.set()
    assert await asyncio.wait_for(joined, HANG_GUARD_SECONDS) == "stopped"
    assert terminal.calls == 1


def test_scheduled_timeout_retries_once_after_the_terminal_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 721 audit: the done callback saw a running row and never tried again."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        clock = FakeClock("2026-12-16T09:05:00Z")
        provider = HeldProvider({_PROMPT}, False, False)
        watchdog = WatchdogGate(monkeypatch, _LIMIT)
        retry = WatchdogGate(monkeypatch, 15)
        claims = _observe_claims(monkeypatch)
        launcher, run_id = _start(settings, provider, clock)
        terminal = TryEndGate(monkeypatch, run_id, 0)
        try:
            await asyncio.wait_for(provider.started(_PROMPT).wait(), HANG_GUARD_SECONDS)
            await _timeout(launcher, run_id, watchdog, terminal)
            assert run_events(settings, run_id) == [("error", "timed_out")]
            run = RunStore(settings.database_path).get_run(run_id)
            assert run is not None and run.schedule_id is not None
            chat = run.require_conversation_id()
            due = clock.now() + timedelta(seconds=15)
            assert pending_retries(settings.database_path) == [
                PendingRetry(run_id, chat, run.schedule_id, due)
            ]
            assert provider.prompts == [_PROMPT]

            provider.release(_PROMPT)
            clock.value = due
            retry.release.set()
            await asyncio.wait_for(provider.completed(_PROMPT).wait(), HANG_GUARD_SECONDS)
            await wait_runs_ended(launcher.tasks)
            original, resumed = runs_of(settings)
            assert original == (run_id, "error", run.schedule_id)
            assert resumed[1:] == ("done", run.schedule_id)
            assert resume_origins(settings.database_path, chat) == {resumed[0]: run_id}
            assert pending_retries(settings.database_path) == []
            assert provider.prompts == [_PROMPT, _PROMPT]
            assert claims == [run_id]
        finally:
            terminal.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("ending", ["outward_timeout", "owner_stop"])
def test_a_scheduled_outward_call_or_owner_stop_never_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ending: str
) -> None:
    """Task 721 controls: do not repeat an outward action or override an owner stop."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({_PROMPT}, False, False)
        watchdog = WatchdogGate(monkeypatch, _LIMIT)
        launcher, run_id = _start(settings, provider, FakeClock("2026-12-16T09:05:00Z"))
        terminal = TryEndGate(monkeypatch, run_id, 0)
        try:
            await asyncio.wait_for(provider.started(_PROMPT).wait(), HANG_GUARD_SECONDS)
            if ending == "outward_timeout":
                RunStore(settings.database_path).append_event(run_id, ToolCall("1", "desktop_act"))
                await _timeout(launcher, run_id, watchdog, terminal)
                assert run_events(settings, run_id) == [("tool_call", None), ("error", "timed_out")]
            else:
                terminal.release.set()
                assert await launcher.stop(run_id) == "stopped"
                assert run_events(settings, run_id) == [("error", "interrupted")]
            assert pending_retries(settings.database_path) == []
            assert only_run_id(settings) == run_id
        finally:
            terminal.release.set()
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


def test_shutdown_during_the_timeout_leaves_the_claim_for_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 721: the finalization, not its cancelled watchdog caller, owns the retry."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        provider = HeldProvider({_PROMPT}, False, False)
        watchdog = WatchdogGate(monkeypatch, _LIMIT)
        launcher, run_id = _start(settings, provider, FakeClock("2026-12-16T09:05:00Z"))
        terminal = TryEndGate(monkeypatch, run_id, 0)
        close: asyncio.Task[None] | None = None
        try:
            await asyncio.wait_for(provider.started(_PROMPT).wait(), HANG_GUARD_SECONDS)
            watchdog.release.set()
            await terminal.wait_entered()
            close = asyncio.create_task(launcher.close())
            await entered()
            assert launcher.stopping() and not close.done()
            terminal.release.set()
            await asyncio.wait_for(close, HANG_GUARD_SECONDS)
            assert run_events(settings, run_id) == [("error", "timed_out")]
            assert [r.original_run_id for r in pending_retries(settings.database_path)] == [run_id]
            assert only_run_id(settings) == run_id
            assert provider.prompts == [_PROMPT]
        finally:
            terminal.release.set()
            provider.release_all()
            if close is None:
                await launcher.close()
            else:
                await close

    asyncio.run(scenario())
