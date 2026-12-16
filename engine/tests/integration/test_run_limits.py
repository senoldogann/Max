"""Runs never hang, pile up or fail silently (task 204).

A store error in the run task's done callback still closes the tab and
advances the chat queue; chat, tidy and text-job runs have their own
watchdogs; and at most ``SCHEDULED_RUN_CONCURRENCY`` scheduled runs are in
flight while chat runs are never held back.
"""

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest

from maxd.agent.run_tokens import RunTokens
from maxd.api import run_launch
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RUN_LIMITS, RunKind, RunLimits, timed_out_message
from maxd.api.text_job import TextJob
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.notify.live_activity_plan import RunOrigin
from maxd.notify.notifier import PushNotifier
from maxd.providers.base import ChatMessage, Done, Error, McpConnection, StreamEvent, TextDelta
from maxd.run_error_detail import NOT_SAVED_MESSAGE
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import ConversationStore, Run, RunStore, connect
from maxd.store.approvals import ApprovalStore
from maxd.store.goals import ScheduleStore
from support.run_lifecycle import DUE as _DUE
from support.run_lifecycle import NOW as _NOW
from support.run_lifecycle import due_clock
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


def _desktop_ready() -> None:
    return None


def _limits(seconds: float, concurrency: int) -> RunLimits:
    return RunLimits(
        chat_seconds=seconds,
        scheduled_seconds=seconds,
        tidy_seconds=seconds,
        text_job_seconds=seconds,
        memory_reflection_seconds=seconds,
        scheduled_concurrency=concurrency,
        advance_retry_seconds=(0.0, 0.0, 0.0),
    )


def _settings(tmp_path: Path) -> Settings:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    return settings


class _Tabs:
    def __init__(self) -> None:
        self.closed: list[str] = []

    async def close_run(self, run_id: str) -> None:
        self.closed.append(run_id)


class _Provider:
    """Answers at once, except prompts starting with ``wait`` hold until released."""

    def __init__(self) -> None:
        self.started: list[str] = []
        self.release = asyncio.Semaphore(0)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        prompt = owner_text(messages[-1])
        self.started.append(prompt)
        yield TextDelta("working")
        if prompt.startswith("wait"):
            await self.release.acquire()
        yield Done()


def _launcher(
    settings: Settings, provider: _Provider, limits: RunLimits, tabs: _Tabs
) -> RunLauncher:
    return _launcher_with(settings, provider, limits, tabs, _broker(settings))


def _broker(settings: Settings) -> ApprovalBroker:
    return ApprovalBroker(ApprovalStore(settings.database_path), 60)


def _launcher_with(
    settings: Settings,
    provider: _Provider,
    limits: RunLimits,
    tabs: _Tabs,
    broker: ApprovalBroker,
) -> RunLauncher:
    tokens = RunTokens()
    return RunLauncher(
        settings,
        provider,
        _desktop_ready,
        RunToolAccess(
            "http://127.0.0.1:1/mcp",
            tokens,
        ),
        broker,
        limits,
        due_clock(),
        tabs,
        disabled_keep_awake(),
    )


async def _finished(settings: Settings, run_id: str) -> Run:
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return run
            await asyncio.sleep(0.01)


async def _until(check: Callable[[], bool]) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not check():
            await asyncio.sleep(0.01)


def _terminal(settings: Settings, run_id: str) -> list[dict[str, object]]:
    events = RunStore(settings.database_path).list_events(run_id, 0)
    return [cast(dict[str, object], e.data) for e in events if e.type in ("done", "error")]


# --- item 1: done callback -------------------------------------------------


@pytest.mark.parametrize("end_failures", [1, 2])
def test_a_store_error_in_the_done_callback_still_closes_the_tab_and_advances(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    end_failures: int,
) -> None:
    """The run task crashes at its final commit, then ending its row fails too."""
    settings = _settings(tmp_path)
    finish = run_launch.finish_chat_message
    end_run = RunStore.try_end_run
    finishes: list[str] = []
    attempts: list[str] = []

    def broken_finish(
        path: Path,
        run: Run,
        event: Error | Done,
        reply: str,
        items_json: str | None = None,
        items_schema: int | None = None,
        tool_digest: str | None = None,
    ) -> bool:
        finishes.append(run.id)
        if len(finishes) == 1:
            raise sqlite3.OperationalError("disk I/O error")
        return finish(path, run, event, reply)

    def flaky_end(store: RunStore, run_id: str, event: Error) -> bool:
        attempts.append(run_id)
        if len(attempts) <= end_failures:
            raise sqlite3.OperationalError("database is locked")
        return end_run(store, run_id, event)

    monkeypatch.setattr(run_launch, "finish_chat_message", broken_finish)
    monkeypatch.setattr(RunStore, "try_end_run", flaky_end)
    tabs = _Tabs()

    async def scenario() -> str:
        launcher = _launcher(settings, _Provider(), RUN_LIMITS, tabs)
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        crashed = launcher.interactive(chat.id, "one", None, ())
        queued = launcher.interactive(chat.id, "two", None, ())
        assert crashed is not None and queued is not None
        if end_failures == 1:
            # The done callback closes the tab only after the crash
            # ending (and its one retry) has run, so waiting for the
            # tab proves both attempts happened. Asserting them here,
            # before waiting on the queued run, makes a removed retry
            # fail at once instead of after the hang guard: without
            # the retry the crashed row stays running and the queued
            # message never runs (task 512).
            await _until(lambda: crashed in tabs.closed)
            assert attempts == [crashed, crashed]
            crashed_row = RunStore(settings.database_path).get_run(crashed)
            assert crashed_row is not None and crashed_row.status == "error"
            # The retry ended the crashed run, so the queued message ran.
            assert (await _finished(settings, queued)).status == "done"
            assert _terminal(settings, crashed) == [
                {"type": "error", "code": "transient", "message": NOT_SAVED_MESSAGE}
            ]
        else:
            # Both tries failed: the row waits for restart recovery, but the
            # callback still ran its cleanup instead of dying half-way.
            await _until(lambda: crashed in tabs.closed)
        await launcher.close()
        return crashed

    with caplog.at_level(logging.WARNING, logger="maxd.api.run_crash"):
        run_id = asyncio.run(scenario())

    assert attempts[:2] == [run_id, run_id]
    assert run_id in tabs.closed
    retry = [r for r in caplog.records if r.getMessage() == "run_crash_end_retry"]
    assert [getattr(r, "run_id", None) for r in retry] == [run_id]
    failed = [r for r in caplog.records if r.getMessage() == "run_crash_end_failed"]
    expected = [run_id] if end_failures == 2 else []
    assert [getattr(r, "run_id", None) for r in failed] == expected


def test_a_scheduled_run_whose_final_write_fails_counts_and_pushes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 512: the unsaved scheduled run ends transient, so it feeds
    the failure streak and pushes like any counted failure, even
    though the commit that would have counted it is what failed."""
    settings = _settings(tmp_path)

    def broken_finish(*args: object, **kwargs: object) -> bool:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(run_launch, "finish_existing_run", broken_finish)
    pushes: list[tuple[str, str, int | None]] = []

    class Notify:
        async def run_ended(
            self,
            record: Run,
            event: Error | Done,
            reply: str,
            owner_visible: bool,
            schedule_failures: int | None = None,
        ) -> None:
            code = event.code if isinstance(event, Error) else "done"
            pushes.append((record.id, code, schedule_failures))

        def live_activity_spawned(self, run: Run, kind: RunOrigin, owner_visible: bool) -> None:
            """The launcher registers every spawn; this fake has no live activity."""

    tabs = _Tabs()

    async def scenario() -> str:
        broker = _broker(settings)
        broker.notify = cast("PushNotifier", Notify())
        launcher = _launcher_with(settings, _Provider(), RUN_LIMITS, tabs, broker)
        due = _due(settings, "hello")
        launcher.scheduled(due)
        # The tab closes after the done callback counted the failure,
        # so the streak is already written here; asserting it before
        # waiting for the push fails fast if the counting is removed.
        await _until(lambda: bool(tabs.closed))
        with closing(connect(settings.database_path)) as db:
            failures = db.execute(
                "SELECT consecutive_failures FROM schedules WHERE id = ?",
                (due.schedule.id,),
            ).fetchone()
        assert failures == (1,)
        await _until(lambda: bool(pushes))
        await launcher.close()
        return due.schedule.id

    asyncio.run(scenario())
    assert len(pushes) == 1
    assert pushes[0][1:] == ("transient", 1)


# --- item 2: watchdogs for every kind --------------------------------------


def test_the_limits_are_the_stated_minutes_and_concurrency() -> None:
    assert (
        RunLimits(
            chat_seconds=30 * 60,
            scheduled_seconds=30 * 60,
            tidy_seconds=5 * 60,
            text_job_seconds=5 * 60,
            scheduled_concurrency=2,
            advance_retry_seconds=(1.0, 5.0, 15.0),
        )
        == RUN_LIMITS
    )


def _only_run(settings: Settings) -> str:
    with closing(connect(settings.database_path)) as db:
        rows = cast(list[tuple[str]], db.execute("SELECT id FROM runs").fetchall())
    assert len(rows) == 1
    return rows[0][0]


def _start(launcher: RunLauncher, settings: Settings, kind: RunKind) -> str:
    match kind:
        case "chat":
            chat = ConversationStore(settings.database_path).create_conversation("chat")
            run_id = launcher.interactive(chat.id, "wait for the page", None, ())
        case "tidy":
            access = RunToolAccess(
                "http://127.0.0.1:1/memory-mcp",
                RunTokens(),
            )
            _ = launcher.consolidate(access, "a long memory")
            run_id = _only_run(settings)
        case "text_job":
            job = TextJob("wait for ideas", "ideas", "Suggest.", "wait", lambda text: text)
            run_id = launcher.text_job(job)
        case "scheduled":
            raise AssertionError("test_run_lifecycle covers the scheduled watchdog")
        case "memory_reflection":
            run_id = launcher.memory_reflection(_hang_reflection)
        case "memory_review":
            raise AssertionError("the review pass has no launcher entry yet")
    assert run_id is not None
    return run_id


async def _hang_reflection(run: Run) -> None:
    await asyncio.Event().wait()


class _Hanging(_Provider):
    """Never finishes on its own, whatever the prompt."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        yield TextDelta("working")
        await asyncio.Event().wait()
        yield Done()


@pytest.mark.parametrize("kind", ["chat", "tidy", "text_job", "memory_reflection"])
def test_a_run_past_its_limit_times_out(tmp_path: Path, kind: RunKind) -> None:
    settings = _settings(tmp_path)

    async def scenario() -> None:
        launcher = _launcher(settings, _Hanging(), _limits(0.05, 2), _Tabs())
        run_id = _start(launcher, settings, kind)
        assert (await _finished(settings, run_id)).status == "error"
        assert _terminal(settings, run_id) == [
            {"type": "error", "code": "timed_out", "message": timed_out_message(kind)}
        ]
        await launcher.close()

    asyncio.run(scenario())


# --- item 3: scheduled concurrency -----------------------------------------


def _due(settings: Settings, prompt: str) -> DueSlot:
    spec = ScheduleSpec(prompt=prompt, kind="once", run_at=_DUE)
    return DueSlot(ScheduleStore(settings.database_path).create(spec, _NOW), _DUE)


def _scheduled_prompts(settings: Settings) -> list[str]:
    """Prompts of the scheduled runs created so far, in start order."""
    with closing(connect(settings.database_path)) as db:
        rows = cast(
            list[tuple[str]],
            db.execute(
                "SELECT s.prompt FROM runs r JOIN schedules s ON s.id = r.schedule_id"
                " ORDER BY r.rowid"
            ).fetchall(),
        )
    return [row[0] for row in rows]


def test_scheduled_runs_wait_their_turn_and_chat_runs_do_not(tmp_path: Path) -> None:
    """A wake fires four slots at once: two start, two wait in slot order."""
    settings = _settings(tmp_path)

    async def scenario() -> None:
        provider = _Provider()
        launcher = _launcher(settings, provider, _limits(60, 2), _Tabs())
        slots = [_due(settings, f"wait {name}") for name in ("a", "b", "c", "d")]
        for due in slots:
            launcher.scheduled(due)
        # The next tick offers the unclaimed slots again; none is doubled.
        for due in slots[2:]:
            launcher.scheduled(due)
        assert _scheduled_prompts(settings) == ["wait a", "wait b"]

        chat = ConversationStore(settings.database_path).create_conversation("chat")
        reply = launcher.interactive(chat.id, "hello", None, ())
        assert reply is not None
        assert (await _finished(settings, reply)).status == "done"
        assert _scheduled_prompts(settings) == ["wait a", "wait b"]

        provider.release.release()
        await _until(lambda: len(_scheduled_prompts(settings)) == 3)
        assert _scheduled_prompts(settings) == ["wait a", "wait b", "wait c"]
        for _ in range(3):
            provider.release.release()
        await _until(lambda: not launcher.tasks)
        assert _scheduled_prompts(settings) == ["wait a", "wait b", "wait c", "wait d"]
        assert sorted(provider.started) == ["hello", "wait a", "wait b", "wait c", "wait d"]
        await launcher.close()

    asyncio.run(scenario())
