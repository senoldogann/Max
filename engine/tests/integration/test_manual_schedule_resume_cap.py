"""Manual scheduled resumes obey the scheduler's admission limits (task 771)."""

import asyncio
from pathlib import Path

import pytest

from maxd.agent.firing_frames import HOOK_FIRING_FRAME
from maxd.api.run_launch import RunLauncher
from maxd.providers.base import Error
from maxd.schedules.due import DueSlot
from maxd.schedules.hooks import hook_run_text
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import claim_scheduled_retry
from support.run_lifecycle import DUE, NOW
from support.run_stop import HeldProvider, stop_launcher, stop_limits, stop_settings
from support.waits import HANG_GUARD_SECONDS


def _schedule(settings: Settings, prompt: str) -> ScheduleOut:
    return ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt=prompt, kind="once", run_at=DUE), NOW
    )


def _cut_off(settings: Settings, prompt: str) -> tuple[ScheduleOut, str]:
    due = _schedule(settings, prompt)
    db = settings.database_path
    run = enqueue(
        db,
        MessageRun(
            None, prompt, settings.provider, "full_auto", DueSlot(due, DUE), kind="scheduled"
        ),
    )
    assert run is not None
    assert claim_next_chat_message(db, run.require_conversation_id()) is not None
    assert RunStore(db).try_end_run(run.id, Error("transient", "Cut off"))
    return due, run.id


def _resume(launcher: RunLauncher, original: str) -> str:
    outcome, resumed = launcher.resume_run(original)
    assert outcome == "created" and resumed is not None
    return resumed


def _status(settings: Settings, run_id: str) -> str:
    run = RunStore(settings.database_path).get_run(run_id)
    assert run is not None
    return run.status


async def _started(provider: HeldProvider, prompt: str) -> None:
    await asyncio.wait_for(provider.started(prompt).wait(), HANG_GUARD_SECONDS)


def test_manual_resume_waits_for_scheduled_capacity_but_owner_resume_does_not(
    tmp_path: Path,
) -> None:
    """Task 771 finding 2: Resume began a third scheduled run with both places taken."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        _, original = _cut_off(settings, "Resume this slot")
        provider = HeldProvider({"First", "Second", "Resume this slot", "Owner"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        first = _schedule(settings, "First")
        second = _schedule(settings, "Second")
        db = settings.database_path
        try:
            launcher.scheduled(DueSlot(first, DUE))
            launcher.scheduled(DueSlot(second, DUE))
            await _started(provider, "First")
            await _started(provider, "Second")
            resumed = _resume(launcher, original)
            assert _status(settings, resumed) == "queued"
            assert launcher.resume_run(original) == ("not_resumable", None)

            chat = ConversationStore(db).create_conversation("Owner")
            owner = accept_chat_message(db, chat.id, "Owner", settings.provider, None)
            assert owner is not None
            assert claim_next_chat_message(db, chat.id) is not None
            assert RunStore(db).try_end_run(owner, Error("transient", "Cut off"))
            _resume(launcher, owner)
            await _started(provider, "Owner")
            assert not provider.started("Resume this slot").is_set()

            [occupied] = RunStore(db).list_for_schedule(first.id, 1)
            assert await launcher.stop(occupied.id, reason="owner") == "stopped"
            await _started(provider, "Resume this slot")
            assert _status(settings, resumed) == "running"
            assert provider.prompts.count("Resume this slot") == 1
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())


@pytest.mark.parametrize("later_owner", [False, True])
def test_held_manual_resumes_recover_after_restart_without_exceeding_cap(
    tmp_path: Path, later_owner: bool
) -> None:
    """Task 771: startup and Hold release cannot bypass admission either."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        schedules = ScheduleStore(settings.database_path)
        originals = [_cut_off(settings, prompt)[1] for prompt in ("A", "B", "C")]
        schedules.set_scheduler_hold(True)
        provider = HeldProvider({"A", "B", "C", "Later owner turn"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            resumes = [_resume(launcher, original) for original in originals]
            assert [_status(settings, run) for run in resumes] == ["queued"] * 3
        finally:
            await launcher.close()

        later = None
        if later_owner:
            db = settings.database_path
            queued = RunStore(db).get_run(resumes[0])
            assert queued is not None
            later = accept_chat_message(
                db, queued.require_conversation_id(), "Later owner turn", settings.provider, None
            )
            assert later is not None
        restarted = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            if later is None:
                restarted.resume_queue()
                assert [_status(settings, run) for run in resumes] == ["queued"] * 3
            schedules.set_scheduler_hold(False)
            restarted.resume_queue()
            if later is not None:
                assert _status(settings, later) == "queued"
            assert [_status(settings, run) for run in resumes] == ["running", "running", "queued"]
            await _started(provider, "A")
            await _started(provider, "B")
            assert await restarted.stop(resumes[0], reason="owner") == "stopped"
            await _started(provider, "C")
            assert set(provider.prompts[:2]) == {"A", "B"}
            if later is not None:
                await _started(provider, "Later owner turn")
        finally:
            provider.release_all()
            await restarted.close()

    asyncio.run(scenario())


def test_manual_resume_waits_behind_same_schedule_in_a_different_chat(tmp_path: Path) -> None:
    """Task 771: the other running attempt need not share the schedule's home chat."""

    async def scenario() -> None:
        settings = stop_settings(tmp_path)
        schedule, original = _cut_off(settings, "Resume the original")
        payload = "Synthetic hook payload"
        hook = f"{HOOK_FIRING_FRAME}\n{hook_run_text(schedule.prompt, payload)}"
        provider = HeldProvider({hook, "Resume the original", "Unrelated retry"}, False, False)
        launcher = stop_launcher(settings, provider, stop_limits(60, 60), None)
        try:
            call = launcher.hook(schedule.id, payload)
            assert call.run_id is not None and call.conversation_id != schedule.conversation_id
            await _started(provider, hook)
            resumed = _resume(launcher, original)
            assert _status(settings, resumed) == "queued"
            _, unrelated = _cut_off(settings, "Unrelated retry")
            assert claim_scheduled_retry(settings.database_path, unrelated, "Continue.", DUE)
            launcher.resume_queue()
            await _started(provider, "Unrelated retry")
            assert _status(settings, call.run_id) == "running"
            assert _status(settings, resumed) == "queued"
            assert await launcher.stop(call.run_id, reason="owner") == "stopped"
            await _started(provider, "Resume the original")
            assert _status(settings, resumed) == "running"
            assert provider.prompts.count("Resume the original") == 1
        finally:
            provider.release_all()
            await launcher.close()

    asyncio.run(scenario())
