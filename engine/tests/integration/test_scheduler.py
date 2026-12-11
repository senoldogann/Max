"""App lifespans use a fake clock and provider; no actual browser, Mac or model calls."""

import asyncio
import json
import logging
import shlex
from collections.abc import AsyncIterator
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import httpx
import pytest

from maxd.agent.prompt import PROMPT_VERSION, SCHEDULED_FIRING_FRAME
from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.api.run_launch import RunLauncher
from maxd.desktop.service import DesktopError
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.providers.claude_cli import ClaudeSubscriptionProvider
from maxd.schedules import scheduler as scheduling
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore, connect
from maxd.store.goals import ScheduleStore
from support.turns import owner_turns
from support.waits import HANG_GUARD_SECONDS


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


class FakeClock:
    def __init__(self, value: str) -> None:
        self.value = _time(value)
        self.delays: asyncio.Queue[float] = asyncio.Queue()
        self.tick: asyncio.Queue[None] = asyncio.Queue()

    def now(self) -> datetime:
        return self.value

    async def sleep(self, seconds: float) -> None:
        await self.delays.put(seconds)
        await self.tick.get()

    async def advance(self, value: str) -> None:
        self.value = _time(value)
        await self.tick.put(None)

    async def slept(self) -> float:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            return await self.delays.get()


class RecordingProvider:
    def __init__(self) -> None:
        self.messages: list[list[ChatMessage]] = []
        self.raw_messages: list[list[ChatMessage]] = []

    async def stream(
        self, messages: list[ChatMessage], system_prompt: str, mcp: McpConnection | None
    ) -> AsyncIterator[StreamEvent]:
        self.raw_messages.append(messages)
        self.messages.append(owner_turns(messages))
        yield TextDelta("done")
        yield Done()


def _seed(settings: Settings, spec: ScheduleSpec) -> str:
    row = ScheduleStore(settings.database_path).create(
        spec, datetime(2026, 12, 10, 8, 0, tzinfo=UTC)
    )
    with closing(connect(settings.database_path)) as db, db:
        db.execute("UPDATE schedules SET created_at=? WHERE id=?", ("2026-12-10T08:00:00Z", row.id))
    return row.id


async def _wait_done(settings: Settings, run_id: str) -> None:
    """A run persists its deltas and outcome on worker threads (task 183),
    so completion is observed by polling, not assumed synchronous."""
    store = RunStore(settings.database_path)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            run = store.get_run(run_id)
            if run is not None and run.status in ("done", "error"):
                return
            await asyncio.sleep(0.01)


def _runs(settings: Settings) -> list[str]:
    with closing(connect(settings.database_path)) as db:
        return [cast(str, row[0]) for row in db.execute("SELECT id FROM runs ORDER BY rowid")]


def test_cron_fires_once_per_slot_even_across_app_restart(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:50Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        schedule_id = _seed(
            settings,
            ScheduleSpec(
                prompt="Summarize", kind="cron", cron="0 9 * * *", approval_mode="full_auto"
            ),
        )
        async with app.router.lifespan_context(app):
            assert await clock.slept() == 10.0
            assert _runs(settings) == []
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            await clock.advance("2026-12-10T09:00:01Z")
            assert await clock.slept() == 60.0
            [first_run] = _runs(settings)
            # Leaving the lifespan interrupts a run still in flight.
            await _wait_done(settings, first_run)

        restarted = create_app(settings, provider)
        async with restarted.router.lifespan_context(restarted):
            assert await clock.slept() == 60.0
            assert len(_runs(settings)) == 1
            await clock.advance("2026-12-13T10:00:00Z")
            assert await clock.slept() == 60.0
            run_ids = _runs(settings)
            assert len(run_ids) == 2
            for run_id in run_ids:
                await _wait_done(settings, run_id)
            assert provider.messages == [[ChatMessage(role="user", text="Summarize")]] * 2
            # The provider prompt carried the firing frame (task 228).
            assert all(
                SCHEDULED_FIRING_FRAME in turn.text
                for turns in provider.raw_messages
                for turn in turns
            )
            store = RunStore(settings.database_path)
            runs = [store.get_run(run_id) for run_id in run_ids]
            assert all(
                run and run.schedule_id == schedule_id and run.status == "done" for run in runs
            )
            assert len({run.conversation_id for run in runs if run}) == 2
        schedule = ScheduleStore(settings.database_path).get(schedule_id)
        assert schedule is not None and schedule.last_slot == _time("2026-12-13T09:00:00Z")
        # The firing frame reached the provider only, never the transcript.
        with closing(connect(settings.database_path)) as db:
            stored = [
                row[0]
                for row in db.execute(
                    "SELECT text FROM messages WHERE role = 'user' ORDER BY rowid"
                )
            ]
        assert stored == ["Summarize", "Summarize"]

    asyncio.run(scenario())


def test_a_finished_schedule_opens_its_own_chat_and_feed_shows_the_final_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = Path(__file__).parents[1] / "unit/providers/fixtures/claude_reply_turns.jsonl"
    executable = tmp_path / "fake-claude"
    executable.write_text(f"#!/bin/sh\ncat >/dev/null\ncat {shlex.quote(str(fixture))}\n")
    executable.chmod(0o700)

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, ClaudeSubscriptionProvider(executable, tmp_path))
        token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
        _seed(
            settings,
            ScheduleSpec(
                prompt="Review weekly notes",
                kind="once",
                run_at=clock.now(),
                approval_mode="ask_risky",
            ),
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
        ) as client:
            chat = await client.post("/v1/conversations", json={"title": "My chat"})
            assert chat.status_code == 201
            original_chat_id = chat.json()["id"]
            async with app.router.lifespan_context(app):
                await clock.slept()
                [run_id] = _runs(settings)
                async with asyncio.timeout(HANG_GUARD_SECONDS):
                    stream = await client.get(f"/v1/runs/{run_id}/events")
                assert stream.status_code == 200
                events = [
                    json.loads(line.removeprefix("data: "))
                    for line in stream.text.splitlines()
                    if line.startswith("data: ")
                ]
                assert [event for event in events if event["type"] == "text_delta"] == [
                    {"type": "text_delta", "text": "I will "},
                    {"type": "text_delta", "text": "check the notes."},
                    {"type": "text_delta", "text": "\n\nThe weekly notes "},
                    {"type": "text_delta", "text": "are ready."},
                ]
                assert events[-1]["type"] == "done"
                feed = await client.get("/v1/feed?limit=1")
                assert feed.status_code == 200
                [item] = feed.json()
                assert item["id"] == run_id
                assert item["summary"] == "The weekly notes are ready."
                scheduled_chat_id = item["conversation_id"]
                assert scheduled_chat_id != original_chat_id
                original = await client.get(f"/v1/conversations/{original_chat_id}/messages")
                assert original.status_code == 200 and original.json() == []
                scheduled = await client.get(f"/v1/conversations/{scheduled_chat_id}/messages")
                assert scheduled.status_code == 200
                assert [(message["role"], message["text"]) for message in scheduled.json()] == [
                    ("user", "Review weekly notes"),
                    ("assistant", "I will check the notes.\n\nThe weekly notes are ready."),
                ]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("provider_name", "mode", "needs_desktop", "message"),
    [
        ("claude-subscription", "full_auto", True, "Unlock the Mac"),
    ],
)
def test_blocked_schedule_records_error_without_calling_provider(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider_name: str,
    mode: str,
    needs_desktop: bool,
    message: str,
) -> None:
    def locked() -> None:
        raise DesktopError("Unlock the Mac before using desktop controls.")

    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        monkeypatch.setattr(app_factory, "require_desktop_ready", locked)
        app = create_app(settings, provider)
        schedule_id = _seed(
            settings,
            ScheduleSpec.model_validate(
                {
                    "prompt": "Tell me",
                    "kind": "once",
                    "run_at": clock.now(),
                    "provider": provider_name,
                    "approval_mode": mode,
                    "needs_desktop": needs_desktop,
                }
            ),
        )
        async with app.router.lifespan_context(app):
            await clock.slept()
            # The blocked run writes its terminal event on a worker thread.
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not _runs(settings):
                    await asyncio.sleep(0.01)
            [run_id] = _runs(settings)
            await _wait_done(settings, run_id)
            assert not provider.messages
            store = RunStore(settings.database_path)
            run = store.get_run(run_id)
            assert run is not None and run.status == "error"
            assert run.provider == provider_name and run.approval_mode == mode
            assert run.schedule_id == schedule_id
            [event] = store.list_events(run_id, 0)
            assert event.type == "error" and message in str(event.data["message"])

    asyncio.run(scenario())


def test_schedule_mutations_reschedule_without_advancing_clock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:47Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("test")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            assert await clock.slept() == 60.0
            created = await client.post(
                "/v1/schedules",
                json={
                    "prompt": "Never start",
                    "kind": "once",
                    "run_at": "2026-12-10T09:00:00Z",
                },
            )
            assert created.status_code == 201
            assert await clock.slept() == 13.0
            url = f"/v1/schedules/{created.json()['id']}"
            patched = await client.patch(url, json={"run_at": "2026-12-10T08:59:54Z"})
            assert patched.status_code == 200
            assert await clock.slept() == 7.0
            removed = await client.delete(url)
            assert removed.status_code == 204
            assert await clock.slept() == 60.0
            assert clock.now() == _time("2026-12-10T08:59:47Z")
            assert not provider.messages

    asyncio.run(scenario())


def test_patch_run_at_stores_utc_and_wakes_scheduler(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:47Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("test")
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            assert await clock.slept() == 60.0
            created = await client.post(
                "/v1/schedules",
                json={
                    "prompt": "Call",
                    "kind": "once",
                    "run_at": "2026-12-10T11:00:00+02:00",
                },
            )
            assert created.status_code == 201
            assert created.json()["run_at"] == "2026-12-10T09:00:00Z"
            assert await clock.slept() == 13.0
            url = f"/v1/schedules/{created.json()['id']}"
            patched = await client.patch(url, json={"run_at": "2026-12-10T10:59:54+02:00"})
            assert patched.status_code == 200
            assert patched.json()["run_at"] == "2026-12-10T08:59:54Z"
            assert await clock.slept() == 7.0
            assert not provider.messages

    asyncio.run(scenario())


def test_rescheduled_one_off_fires_once_more_at_its_new_time(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:50Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("test")
        # Ask Risky: moving a Full Auto schedule needs a device proof
        # (task 278, covered in test_device_proof_schedule_modes.py),
        # and the mode is not what this test is about.
        schedule_id = _seed(
            settings,
            ScheduleSpec(
                prompt="Tell me",
                kind="once",
                run_at=_time("2026-12-10T09:00:00Z"),
                approval_mode="ask_risky",
            ),
        )
        url = f"/v1/schedules/{schedule_id}"
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            assert await clock.slept() == 10.0
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            assert len(_runs(settings)) == 1
            # Pausing the spent one-off still works and keeps its slot.
            paused = await client.patch(url, json={"enabled": False})
            assert paused.status_code == 200, paused.text
            assert paused.json()["last_slot"] == "2026-12-10T09:00:00Z"
            assert await clock.slept() == 60.0
            moved = await client.patch(
                url, json={"run_at": "2026-12-10T10:00:00Z", "enabled": True}
            )
            assert moved.status_code == 200, moved.text
            assert moved.json()["last_slot"] is None
            assert await clock.slept() == 60.0
            await clock.advance("2026-12-10T09:59:59Z")
            assert await clock.slept() == 1.0
            assert len(_runs(settings)) == 1
            await clock.advance("2026-12-10T10:00:00Z")
            assert await clock.slept() == 60.0
            assert len(_runs(settings)) == 2
            await clock.advance("2026-12-10T10:01:00Z")
            assert await clock.slept() == 60.0
            assert len(_runs(settings)) == 2
            for run_id in _runs(settings):
                await _wait_done(settings, run_id)
            assert provider.messages == [[ChatMessage(role="user", text="Tell me")]] * 2
            paused_again = await client.patch(url, json={"enabled": False})
            assert paused_again.status_code == 200, paused_again.text
            assert paused_again.json()["last_slot"] == "2026-12-10T10:00:00Z"
            assert await clock.slept() == 60.0
        schedule = ScheduleStore(settings.database_path).get(schedule_id)
        assert schedule is not None and schedule.last_slot == _time("2026-12-10T10:00:00Z")

    asyncio.run(scenario())


@pytest.mark.parametrize("phase", ["fire", "slot"])
def test_failed_schedule_is_logged_and_other_schedule_still_runs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    phase: str,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        good_id = _seed(
            settings,
            ScheduleSpec(prompt="Good", kind="once", run_at=clock.now(), approval_mode="full_auto"),
        )
        bad_id = _seed(
            settings,
            ScheduleSpec(
                prompt="Bad",
                kind="once",
                run_at=_time("2026-12-10T08:59:00Z"),
                approval_mode="full_auto",
            ),
        )
        original_fire = RunLauncher.scheduled
        original_slots = scheduling.due_slots

        def fail_fire(launcher: RunLauncher, due: DueSlot) -> None:
            if due.schedule.id == bad_id:
                raise RuntimeError("fixture cannot enqueue")
            original_fire(launcher, due)

        def fail_math(rows: list[ScheduleOut], now: datetime) -> list[DueSlot]:
            if any(row.id == bad_id for row in rows):
                raise ValueError("fixture cannot calculate")
            return original_slots(rows, now)

        if phase == "fire":
            monkeypatch.setattr(RunLauncher, "scheduled", fail_fire)
        else:
            monkeypatch.setattr(scheduling, "due_slots", fail_math)
        async with app.router.lifespan_context(app):
            assert await clock.slept() == 60.0
            [run_id] = _runs(settings)
            await _wait_done(settings, run_id)
            run = RunStore(settings.database_path).get_run(run_id)
            assert run is not None and run.schedule_id == good_id and run.status == "done"
            assert RunStore(settings.database_path).prompt_version(run_id) == PROMPT_VERSION
            assert any(
                rec.message == f"schedule_{phase}_failed"
                and getattr(rec, "schedule_id", None) == bad_id
                and rec.exc_info
                for rec in caplog.records
            )
            await clock.advance("2026-12-10T09:01:00Z")
            assert await clock.slept() == 60.0
            assert _runs(settings) == [run_id]

    asyncio.run(scenario())


def test_mismatched_stored_schedule_is_skipped_without_consuming_its_slot(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("test")
        schedule_id = _seed(
            settings,
            ScheduleSpec(
                prompt="Tell me",
                kind="once",
                run_at=clock.now(),
                provider="opencode-go",
                approval_mode="ask_risky",
            ),
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            with caplog.at_level(logging.WARNING, logger="maxd.api.run_launch"):
                assert await clock.slept() == 60.0
                await clock.advance("2026-12-10T09:01:00Z")
                assert await clock.slept() == 60.0
            assert not provider.messages
            assert _runs(settings) == []
            schedule = ScheduleStore(settings.database_path).get(schedule_id)
            assert schedule is not None and schedule.last_slot is None
            listed = await client.get("/v1/schedules")
            assert listed.status_code == 200
            assert listed.json()[0]["blocked"] == {
                "kind": "provider_mismatch",
                "provider": "opencode-go",
                "configured_provider": "claude-subscription",
            }
        blocked = [record for record in caplog.records if record.message == "schedule_blocked"]
        assert len(blocked) == 1
        # The structured fields arrive through logging's `extra`, so they live
        # in the record's __dict__ rather than as declared attributes.
        fields = blocked[0].__dict__
        assert fields["schedule_id"] == schedule_id
        assert fields["provider"] == "opencode-go"
        assert fields["configured_provider"] == "claude-subscription"

    asyncio.run(scenario())


def test_blocked_schedule_runs_once_after_the_provider_is_fixed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        blocked_app = create_app(settings, provider)
        schedule_id = _seed(
            settings,
            ScheduleSpec(
                prompt="Tell me",
                kind="once",
                run_at=clock.now(),
                provider="opencode-go",
                approval_mode="ask_risky",
            ),
        )
        async with blocked_app.router.lifespan_context(blocked_app):
            assert await clock.slept() == 60.0
            assert _runs(settings) == []

        await clock.advance("2026-12-10T09:05:00Z")
        fixed = Settings(data_dir=tmp_path, provider="opencode-go")
        fixed_app = create_app(fixed, provider)
        async with fixed_app.router.lifespan_context(fixed_app):
            assert await clock.slept() == 60.0
            [run_id] = _runs(settings)
            await _wait_done(settings, run_id)
            run = RunStore(settings.database_path).get_run(run_id)
            assert run is not None and run.status == "done"
            assert run.schedule_id == schedule_id and run.provider == "opencode-go"
            assert provider.messages == [[ChatMessage(role="user", text="Tell me")]]
            await clock.advance("2026-12-10T09:06:00Z")
            assert await clock.slept() == 60.0
            assert _runs(settings) == [run_id]
        schedule = ScheduleStore(settings.database_path).get(schedule_id)
        assert schedule is not None and schedule.last_slot == _time("2026-12-10T09:00:00Z")

    asyncio.run(scenario())


def test_follow_up_in_a_scheduled_chat_keeps_the_schedule_approval_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = DeviceTokenStore(settings.database_path).create_device_token("test")
        _seed(
            settings,
            ScheduleSpec(
                prompt="Tell me",
                kind="once",
                run_at=clock.now(),
                approval_mode="ask_risky",
            ),
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            assert await clock.slept() == 60.0
            [run_id] = _runs(settings)
            store = RunStore(settings.database_path)
            run = store.get_run(run_id)
            assert run is not None and run.approval_mode == "ask_risky"
            chats = await client.get("/v1/conversations")
            assert chats.status_code == 200
            [chat] = [row for row in chats.json() if row["id"] == run.conversation_id]
            assert chat["approval_mode"] == "ask_risky"
            follow_up = await client.post(
                f"/v1/conversations/{run.conversation_id}/messages",
                json={"text": "And then?"},
            )
            assert follow_up.status_code == 201, follow_up.text
            follow_run = store.get_run(follow_up.json()["run_id"])
            assert follow_run is not None and follow_run.approval_mode == "ask_risky"

    asyncio.run(scenario())


def test_builtin_and_clock_failures_do_not_stop_the_scheduler(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        from maxd.store.db import initialize_database

        initialize_database(settings.database_path)
        store = ScheduleStore(settings.database_path)
        due_id = _seed(
            settings,
            ScheduleSpec(
                prompt="Due",
                kind="once",
                run_at=_time("2026-12-10T09:00:00Z"),
                approval_mode="full_auto",
            ),
        )
        fired: list[str] = []
        builtin_calls = 0

        async def check_builtin(_now: datetime) -> None:
            nonlocal builtin_calls
            builtin_calls += 1
            if builtin_calls == 1:
                raise RuntimeError("fixture builtin failure")

        class FlakyClock:
            def __init__(self) -> None:
                self.sleeps = 0

            def now(self) -> datetime:
                return _time("2026-12-10T09:00:00Z")

            async def sleep(self, seconds: float) -> None:
                self.sleeps += 1
                if self.sleeps == 1:
                    raise RuntimeError("fixture clock failure")
                await asyncio.Event().wait()

        scheduler = scheduling.Scheduler(
            store,
            lambda due: fired.append(due.schedule.id),
            FlakyClock(),
            asyncio.Event(),
            check_builtin,
            failure_backoff_seconds=0.01,
        )
        with caplog.at_level(logging.ERROR, logger="maxd.schedules.scheduler"):
            task = asyncio.create_task(scheduler.run())
            try:
                async with asyncio.timeout(HANG_GUARD_SECONDS):
                    while builtin_calls < 2:
                        await asyncio.sleep(0.01)
                # The loop survived both failures and ticked again; the
                # fake fire does not consume the slot, so it may fire twice.
                assert due_id in fired
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        failures = [rec for rec in caplog.records if rec.message == "scheduler_loop_failed"]
        assert sorted(rec.__dict__["where"] for rec in failures) == ["check_builtin", "wait"]
        assert all(rec.__dict__["error_type"] == "RuntimeError" for rec in failures)

    asyncio.run(scenario())


def test_one_invalid_schedule_row_is_skipped_and_the_rest_fire(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T09:00:00Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        token = app.state.token_store.create_device_token("test")
        good_id = _seed(
            settings,
            ScheduleSpec(prompt="Good", kind="once", run_at=clock.now(), approval_mode="full_auto"),
        )
        bad_id = _seed(
            settings,
            ScheduleSpec(prompt="Bad", kind="cron", cron="0 9 * * *", approval_mode="full_auto"),
        )
        with closing(connect(settings.database_path)) as db, db:
            db.execute("UPDATE schedules SET cron='not a cron' WHERE id=?", (bad_id,))
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            with caplog.at_level(logging.ERROR, logger="maxd.store.goals"):
                assert await clock.slept() == 60.0
                [run_id] = _runs(settings)
                run = RunStore(settings.database_path).get_run(run_id)
                assert run is not None and run.schedule_id == good_id
                await clock.advance("2026-12-10T09:01:00Z")
                assert await clock.slept() == 60.0
            listed = await client.get("/v1/schedules")
            assert listed.status_code == 200
            assert [row["id"] for row in listed.json()] == [good_id]
        invalid = [rec for rec in caplog.records if rec.message == "schedule_row_invalid"]
        assert len(invalid) == 1
        assert invalid[0].__dict__["schedule_id"] == bad_id
        assert invalid[0].__dict__["error_type"] == "ValidationError"

    asyncio.run(scenario())
