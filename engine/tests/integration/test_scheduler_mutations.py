"""Schedule mutations reschedule the loop without advancing the clock."""

import asyncio
from pathlib import Path

import httpx
import pytest

from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.providers.base import ChatMessage
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import ScheduleStore
from support.scheduler_fixture import (
    FakeClock,
    RecordingProvider,
    parse_time,
    run_ids,
    seed_schedule,
    wait_runs_ended,
)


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
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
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
            assert clock.now() == parse_time("2026-12-10T08:59:47Z")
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
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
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
    """A rescheduled one-off runs once more at its new time, and only then.

    Flaked once in the runner full suite of #516 (load 28 on 12 CPUs, task
    622): the test advanced to the new time without waiting for the first
    run to end. Still in flight, that run held its schedule's place, so the
    new slot waited in the queue (one run per schedule) and no second run
    row existed yet. The test now waits for each run's task to end before
    it moves the fake clock on.
    """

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
        schedule_id = seed_schedule(
            settings,
            ScheduleSpec(
                prompt="Tell me",
                kind="once",
                run_at=parse_time("2026-12-10T09:00:00Z"),
                approval_mode="ask_risky",
            ),
        )
        url = f"/v1/schedules/{schedule_id}"
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            assert await clock.slept() == 10.0
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            assert len(run_ids(settings)) == 1
            # The new slot must not find this run still holding its place.
            await wait_runs_ended(app.state.run_tasks)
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
            assert len(run_ids(settings)) == 1
            await clock.advance("2026-12-10T10:00:00Z")
            assert await clock.slept() == 60.0
            assert len(run_ids(settings)) == 2
            await clock.advance("2026-12-10T10:01:00Z")
            assert await clock.slept() == 60.0
            assert len(run_ids(settings)) == 2
            await wait_runs_ended(app.state.run_tasks)
            assert provider.messages == [
                [ChatMessage(role="user", text="Tell me")],
                [
                    ChatMessage(role="user", text="Tell me"),
                    ChatMessage(role="assistant", text="done"),
                    ChatMessage(role="user", text="Tell me"),
                ],
            ]
            paused_again = await client.patch(url, json={"enabled": False})
            assert paused_again.status_code == 200, paused_again.text
            assert paused_again.json()["last_slot"] == "2026-12-10T10:00:00Z"
            assert await clock.slept() == 60.0
        schedule = ScheduleStore(settings.database_path).get(schedule_id)
        assert schedule is not None and schedule.last_slot == parse_time("2026-12-10T10:00:00Z")

    asyncio.run(scenario())
