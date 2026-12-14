"""A failing schedule, row or builtin check does not stop the scheduler."""

import asyncio
import logging
from contextlib import closing
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from maxd.agent.prompt_version import PROMPT_VERSION
from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.run_launch import RunLauncher
from maxd.schedules import scheduler as scheduling
from maxd.schedules.due import DueSlot
from maxd.schedules.models import ScheduleOut, ScheduleSpec
from maxd.settings import Settings
from maxd.store import DeviceTokenStore, RunStore, connect
from maxd.store.goals import ScheduleStore
from support.scheduler_fixture import (
    FakeClock,
    RecordingProvider,
    parse_time,
    run_ids,
    seed_schedule,
    wait_done,
)
from support.waits import HANG_GUARD_SECONDS


@pytest.mark.parametrize("phase", ["fire", "slot"])
def test_failed_schedule_is_logged_and_other_schedule_stillrun_ids(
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
        good_id = seed_schedule(
            settings,
            ScheduleSpec(prompt="Good", kind="once", run_at=clock.now(), approval_mode="full_auto"),
        )
        bad_id = seed_schedule(
            settings,
            ScheduleSpec(
                prompt="Bad",
                kind="once",
                run_at=parse_time("2026-12-10T08:59:00Z"),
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
            [run_id] = run_ids(settings)
            await wait_done(settings, run_id)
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
            assert run_ids(settings) == [run_id]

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
        schedule_id = seed_schedule(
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
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            with caplog.at_level(logging.WARNING, logger="maxd.api.run_launch"):
                assert await clock.slept() == 60.0
                await clock.advance("2026-12-10T09:01:00Z")
                assert await clock.slept() == 60.0
            assert not provider.messages
            assert run_ids(settings) == []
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


def test_builtin_and_clock_failures_do_not_stop_the_scheduler(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        from maxd.store.db import initialize_database

        initialize_database(settings.database_path)
        store = ScheduleStore(settings.database_path)
        due_id = seed_schedule(
            settings,
            ScheduleSpec(
                prompt="Due",
                kind="once",
                run_at=parse_time("2026-12-10T09:00:00Z"),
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
                return parse_time("2026-12-10T09:00:00Z")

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
        good_id = seed_schedule(
            settings,
            ScheduleSpec(prompt="Good", kind="once", run_at=clock.now(), approval_mode="full_auto"),
        )
        bad_id = seed_schedule(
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
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            ) as client,
        ):
            with caplog.at_level(logging.ERROR, logger="maxd.store.goals"):
                assert await clock.slept() == 60.0
                [run_id] = run_ids(settings)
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
