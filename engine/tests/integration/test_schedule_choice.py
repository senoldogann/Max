"""The model and effort a run asks for: the settings value or a schedule's own choice."""

import asyncio
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maxd.api import app as app_factory
from maxd.api import create_app
from maxd.model_choice import ModelChoice
from maxd.schedules.models import ScheduleSpec
from maxd.settings import Settings
from maxd.store.local_token import ensure_local_token
from maxd.store.tokens import DeviceTokenStore
from support.scheduler_fixture import (
    FakeClock,
    RecordingProvider,
    run_ids,
    seed_schedule,
    wait_done,
)


def _fire_one_schedule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: ScheduleSpec
) -> list[ModelChoice]:
    """One scheduled run through the real scheduler; the choices it asked for."""

    async def scenario() -> list[ModelChoice]:
        settings = Settings(data_dir=tmp_path, claude_model="opus", claude_effort="low")
        provider = RecordingProvider()
        clock = FakeClock("2026-12-10T08:59:50Z")
        monkeypatch.setattr(app_factory, "SystemClock", lambda: clock)
        app = create_app(settings, provider)
        seed_schedule(settings, spec)
        async with app.router.lifespan_context(app):
            assert await clock.slept() == 10.0
            await clock.advance("2026-12-10T09:00:00Z")
            assert await clock.slept() == 60.0
            await clock.advance("2026-12-10T09:00:01Z")
            assert await clock.slept() == 60.0
            [run_id] = run_ids(settings)
            await wait_done(settings, run_id)
        return provider.choices

    return asyncio.run(scenario())


_CRON = ScheduleSpec(prompt="Summarize", kind="cron", cron="0 9 * * *", approval_mode="full_auto")


def test_a_schedule_that_pins_a_model_and_effort_asks_for_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    choices = _fire_one_schedule(
        tmp_path, monkeypatch, _CRON.model_copy(update={"model": "haiku", "effort": "high"})
    )
    assert choices == [ModelChoice("haiku", "high")]


def test_a_schedule_without_its_own_choice_follows_the_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _fire_one_schedule(tmp_path, monkeypatch, _CRON) == [ModelChoice("opus", "low")]


def test_only_the_local_choice_route_changes_a_schedule_override(tmp_path: Path) -> None:
    """Task 341: new model choices do not change the legacy schedule request or proof."""
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    tokens = DeviceTokenStore(settings.database_path)
    token_file = ensure_local_token(tokens, tmp_path)
    local = {"X-Max-API": "3", "Authorization": f"Bearer {token_file.read_text().strip()}"}
    phone = {"X-Max-API": "3", "Authorization": f"Bearer {tokens.create_device_token('Phone')}"}
    body = {"model": "haiku", "effort": "high"}
    with (
        cast(httpx.Client, TestClient(app)) as mac,
        cast(httpx.Client, TestClient(cast(FastAPI, app.state.tailnet_app))) as tail,
    ):
        spec = {"prompt": "Summarize", "kind": "cron", "cron": "0 9 * * *", "timezone": "Etc/UTC"}
        assert mac.post("/v1/schedules", headers=local, json={**spec, **body}).status_code == 422
        created = mac.post("/v1/schedules", headers=local, json=spec)
        assert created.status_code == 201
        path = f"/v1/schedules/{created.json()['id']}"
        assert mac.patch(path, headers=local, json=body).status_code == 422
        assert tail.put(f"{path}/claude", headers=phone, json=body).status_code == 404
        assert mac.put(f"{path}/claude", headers=phone, json=body).status_code == 403
        assert mac.put(f"{path}/claude", headers=local, json=body).status_code == 200
        assert mac.patch(path, headers=local, json={"enabled": False}).status_code == 200
        updated = mac.get(path, headers=local).json()
        assert {k: updated[k] for k in body} == body
        assert updated["approval_mode"] == "ask_risky"
        assert updated["last_slot"] == created.json()["last_slot"]
        endpoint = f"{path}/claude"
        # Empty and default use the CLI's choices, not the engine settings.
        default = {"model": "", "effort": "default"}
        reset = mac.put(endpoint, headers=local, json=default)
        assert reset.status_code == 200
        assert {k: reset.json()[k] for k in default} == default
        for invalid in ({"model": "not a model"}, {"effort": "max"}):
            assert mac.put(endpoint, headers=local, json={**default, **invalid}).status_code == 422
        assert mac.get(path, headers=local).json()["model"] == ""
        cleared = mac.put(endpoint, headers=local, json={"model": None, "effort": None})
        assert cleared.status_code == 200
        assert cleared.json()["model"] is None and cleared.json()["effort"] is None
