"""Claim-time scheduled retry regressions from the task 721 audit (message 6869)."""

import asyncio
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from pytest import MonkeyPatch

from maxd.api import run_launch
from maxd.api.run_launch import RunLauncher
from maxd.api.run_plans import RunPlans
from maxd.api.scheduled_launch import scheduled_claim
from maxd.providers.base import Done, Error, TextDelta
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.store import ConversationStore, Run, RunStore, chat_queue, connect
from maxd.store.chat_queue import claim_next_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import claim_scheduled_retry
from support.run_lifecycle import DUE, NOW, wait_finished
from support.run_resume import TurnProvider, wait_idle
from support.run_stop import run_events, stop_launcher, stop_limits, stop_settings
from support.turns import owner_text


@pytest.mark.parametrize("mode", ["already_held", "hold_at_claim", "anchor"])
def test_a_failed_owner_turn_during_hold_is_not_a_scheduled_retry_prompt(
    tmp_path: Path, monkeypatch: MonkeyPatch, mode: str
) -> None:
    """An automatic retry was queued in Hold, then ran a newer failed owner turn."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        db = settings.database_path
        schedules = ScheduleStore(db)
        runs = RunStore(db)
        chat = ConversationStore(db).create_conversation("Reminder chat")
        original = _original_scheduled_run(schedules, chat.id, settings.provider)
        assert claim_scheduled_retry(db, original.id, "Continue.", DUE)
        next_due = schedules.create(
            ScheduleSpec(prompt="Next schedule", kind="once", run_at=DUE), NOW
        )
        next_home = next_due.conversation_id
        assert next_home is not None
        provider = TurnProvider(
            [[Error("transient", "Owner turn failed")], [TextDelta("Done"), Done()]]
        )
        limits = replace(stop_limits(60, 60), scheduled_concurrency=1)
        launcher = stop_launcher(settings, provider, limits, None)
        try:
            _resume_held_queue(launcher, schedules, monkeypatch, mode)
            launcher.scheduled(DueSlot(next_due, DUE))
            assert runs.list_runs(next_home) == []
            [retry] = [r for r in runs.list_runs(chat.id) if r.id != original.id]
            assert retry.status == "queued" and not provider.calls
            owner = launcher.interactive(chat.id, "New owner turn", None)
            assert owner is not None
            assert (await wait_finished(settings, owner)).status == "error"
            if mode == "anchor":
                plans = RunPlans(settings, None, None, lambda: DUE)
                candidate = scheduled_claim(
                    db, retry, settings.provider, lambda: None, plans.chat_plan, plans.choice
                )
                assert candidate.failure is None
                assert owner_text(candidate.plan.prompt().history[-1]) == "Original schedule"
                return
            diagnostic = _observe_terminal(monkeypatch, db, retry.id)
            schedules.set_scheduler_hold(False)
            launcher.resume_queue()
            await wait_idle(launcher)

            prompts = [owner_text(messages[-1]) for messages, _ in provider.calls]
            assert prompts == ["New owner turn", "Next schedule"], prompts
            [other] = runs.list_runs(next_home)
            assert other.status == "done"
            _assert_retry_record(db, original.id, retry.id)
            assert run_events(settings, retry.id) == [("error", "interrupted")]
            assert diagnostic == ["terminal", "notify"]
        finally:
            await launcher.close()

    asyncio.run(scenario())


def _original_scheduled_run(schedules: ScheduleStore, chat: str, provider: str) -> Run:
    db = schedules.database_path
    schedule = schedules.create_from_chat(
        ScheduleSpec(prompt="Original schedule", kind="once", run_at=DUE), NOW, chat
    )
    original = enqueue(
        db,
        MessageRun(
            None, schedule.prompt, provider, "full_auto", DueSlot(schedule, DUE), kind="scheduled"
        ),
    )
    assert original is not None
    assert claim_next_chat_message(db, chat) is not None
    assert RunStore(db).try_end_run(original.id, Error("transient", "Original cut off"))
    return original


def _resume_held_queue(
    launcher: RunLauncher, schedules: ScheduleStore, monkeypatch: MonkeyPatch, mode: str
) -> None:
    if mode != "hold_at_claim":
        assert schedules.set_scheduler_hold(True).paused
        launcher.resume_queue()
        return

    # The retry is already durable when the claimant observes Hold off.
    # Commit Hold on a separate connection before its claim transaction starts.
    def claim_after_hold(
        path: Path, chat: str, *, include_scheduled: bool, reserved_schedules: tuple[str, ...]
    ) -> Run | None:
        assert include_scheduled
        assert schedules.set_scheduler_hold(True).paused
        return claim_next_chat_message(
            path, chat, include_scheduled=include_scheduled, reserved_schedules=reserved_schedules
        )

    with monkeypatch.context() as scope:
        scope.setattr(run_launch, "claim_next_chat_message", claim_after_hold)
        launcher.resume_queue()
    assert schedules.scheduler_hold().paused


def _assert_retry_record(path: Path, original: str, retry: str) -> None:
    with closing(connect(path)) as db:
        row = db.execute(
            "SELECT rr.skipped, r.status, r.chat_started FROM run_resumes rr"
            " JOIN runs r ON r.id = rr.new_run_id WHERE rr.original_run_id = ? AND r.id = ?",
            (original, retry),
        ).fetchone()
    assert row == ("chat_moved_on", "error", 0)


def _observe_terminal(monkeypatch: MonkeyPatch, path: Path, target: str) -> list[str]:
    sequence: list[str] = []
    write = chat_queue.write_run_end
    notify = chat_queue.notify_run_changed

    def terminal(run_id: str, event: Error | Done, started_at: str, ended_at: str) -> None:
        if run_id == target:
            with closing(connect(path)) as db:
                row = db.execute(
                    "SELECT status, activity_outcome FROM runs WHERE id = ?", (run_id,)
                ).fetchone()
            assert isinstance(event, Error) and row == ("error", event.message)
            sequence.append("terminal")
        write(run_id, event, started_at, ended_at)

    def woke(database_path: Path, run_id: str) -> None:
        if run_id == target:
            sequence.append("notify")
        notify(database_path, run_id)

    monkeypatch.setattr(chat_queue, "write_run_end", terminal)
    monkeypatch.setattr(chat_queue, "notify_run_changed", woke)
    return sequence
