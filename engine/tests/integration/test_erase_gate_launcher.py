"""The erase gate at the launcher and the browser (recheck-386-r2, fix 1).

Found in recheck-386-r2: once the erase ran off the event loop, the launcher
stayed open for the whole erase, so a scheduled fire, a scheduled retry, a
resume, a hook call or a browser action could start on the data being
erased. Every test builds ``Settings(data_dir=tmp_path)``.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.resume_note import resume_note, summarize_cut_off
from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.replay_store import RecipeStore
from maxd.browser.service import BrowserErasing, BrowserService
from maxd.browser.teach_service import TeachErasing, TeachService
from maxd.engine_closing import EngineErasing
from maxd.providers.base import Done, Error, TextDelta
from maxd.recovery import INTERRUPTED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.goals import ScheduleStore
from maxd.store.run_queue import MessageRun, enqueue
from maxd.store.run_resume import claim_scheduled_retry
from support.run_resume import DUE, NOW, TurnProvider, launcher_for, runs_of
from support.waits import HANG_GUARD_SECONDS


def test_no_scheduled_slot_fires_while_the_erase_runs(tmp_path: Path) -> None:
    """recheck-386-r2 fix 1: a scheduler tick during the erase stored a run
    in the home chat and started it on the pre-erase memory."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = TurnProvider([[TextDelta("done"), Done()]])
        launcher = launcher_for(settings, provider, retry_seconds=15)
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(prompt="Check the inbox", kind="once", run_at=DUE), NOW
        )
        with launcher.erase_gate.held():
            launcher.scheduled(DueSlot(schedule, DUE))
            await asyncio.sleep(0)
            assert runs_of(settings) == []
        assert provider.calls == []
        await launcher.close()

    asyncio.run(scenario())


def test_every_owner_start_is_refused_while_the_erase_runs(tmp_path: Path) -> None:
    """recheck-386-r2 fix 1: the chat send, the Mac's resend, a revise, a
    resume and a hook call all went through while the erase ran."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = TurnProvider([])
        launcher = launcher_for(settings, provider, retry_seconds=15)
        chat = ConversationStore(settings.database_path).create_conversation("Plan")
        schedule = ScheduleStore(settings.database_path).create(
            ScheduleSpec(prompt="Check the inbox", kind="once", run_at=DUE), NOW
        )
        with launcher.erase_gate.held():
            with pytest.raises(EngineErasing):
                _ = launcher.interactive(chat.id, "hi", "a" * 32)
            with pytest.raises(EngineErasing):
                _ = launcher.revise(chat.id, "a" * 32, None)
            with pytest.raises(EngineErasing):
                _ = launcher.resume_run("missing")
            with pytest.raises(EngineErasing):
                _ = launcher.hook(schedule.id, "{}")
            with pytest.raises(EngineErasing):
                launcher.refuse_when_closing()
        assert runs_of(settings) == []
        assert provider.calls == []
        # Lowered, the launcher starts runs again.
        launcher.refuse_when_closing()
        await launcher.close()

    asyncio.run(scenario())


def _pending_retry(settings: Settings) -> None:
    RunStore(settings.database_path).initialize()
    schedule = ScheduleStore(settings.database_path).create(
        ScheduleSpec(prompt="Check the inbox", kind="once", run_at=DUE), NOW
    )
    message = MessageRun(
        None, schedule.prompt, schedule.provider, schedule.approval_mode, DueSlot(schedule, DUE)
    )
    record = enqueue(settings.database_path, message)
    assert record is not None
    RunStore(settings.database_path).interrupt_run(record.id, INTERRUPTED_MESSAGE)
    note = resume_note(summarize_cut_off([Error("interrupted", INTERRUPTED_MESSAGE)]))
    due = datetime.now(UTC) - timedelta(seconds=1)
    assert claim_scheduled_retry(settings.database_path, record.id, note, due)


def test_a_scheduled_retry_waits_for_the_erase_and_fires_after(tmp_path: Path) -> None:
    """recheck-386-r2 fix 1: a scheduled retry due during the erase fired a
    run that read the pre-erase memory."""

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = TurnProvider([[TextDelta("Checked."), Done()]])
        launcher = launcher_for(settings, provider, retry_seconds=15)
        _pending_retry(settings)
        with launcher.erase_gate.held():
            launcher.resume_queue()
            for _ in range(5):
                await asyncio.sleep(0)
            assert len(runs_of(settings)) == 1
        # The gate going down resumes the queues, so a failed erase strands nothing.
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while len(runs_of(settings)) < 2 or runs_of(settings)[1][1] != "done":
                await asyncio.sleep(0.01)
        await launcher.close()

    asyncio.run(scenario())


class _Chrome:
    def __init__(self) -> None:
        self.starts = 0
        # Read by the service before a launch since task 555 (PR #418).
        self.is_started = False

    async def start(self) -> None:
        self.starts += 1

    async def close(self) -> None:
        return None


def _browser(chrome: _Chrome) -> BrowserService:
    config = BrowserConfig(
        profile_dir=Path("/tmp/max-test-profile"), runs_dir=Path("/tmp/max-test-runs")
    )
    return BrowserService(config, cast(ChromeSession, chrome), 0.05)


def test_no_browser_action_relaunches_chrome_while_the_erase_runs() -> None:
    """recheck-386-r2 fix 1: a browser action during the erase relaunched
    Chrome on the not-yet-deleted profile, reopening review-386 finding 4."""

    async def scenario() -> None:
        chrome = _Chrome()
        browser = _browser(chrome)
        with browser.erase_gate.held(), pytest.raises(BrowserErasing):
            _ = await browser.session()
        assert chrome.starts == 0
        _ = await browser.session()
        assert chrome.starts == 1

    asyncio.run(scenario())


def test_no_lesson_starts_while_the_erase_runs(tmp_path: Path) -> None:
    """recheck-386-r2 fix 1: starting a teach lesson launched Chrome without
    the launcher, so the gate there did not cover it."""

    async def scenario() -> None:
        chrome = _Chrome()
        browser = _browser(chrome)
        teach = TeachService(
            browser.open_teach_tab,
            RecipeStore(tmp_path / "browser-actions"),
            engine_ports=frozenset(),
            seconds=60,
        )
        with browser.erase_gate.held(), pytest.raises(TeachErasing):
            _ = await teach.start()
        assert chrome.starts == 0
        assert teach.state().lesson_id is None

    asyncio.run(scenario())
