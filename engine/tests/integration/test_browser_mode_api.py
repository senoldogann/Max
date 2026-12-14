"""Browser mode HTTP routes: local only, persisted, no restart (task 554)."""

import asyncio
import json
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI

from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token


def _app(tmp_path: Path) -> tuple[FastAPI, dict[str, str]]:
    settings = Settings.load({"MAX_DATA_DIR": str(tmp_path)})
    application = create_app(settings, None)
    token = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    return application, {
        "X-Max-API": "3",
        "Authorization": f"Bearer {token.read_text().strip()}",
    }


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local.test")


def test_mode_defaults_to_own_and_switching_to_own_persists(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)

    async def run() -> None:
        async with _client(app) as client:
            response = await client.get("/v1/browser/mode", headers=auth)
            assert response.status_code == 200
            assert response.json() == {"mode": "own"}
            response = await client.put("/v1/browser/mode", headers=auth, json={"mode": "own"})
            assert response.status_code == 200
            assert response.json() == {"mode": "own"}

    asyncio.run(run())
    saved = json.loads((tmp_path / "browser-mode.json").read_text(encoding="utf-8"))
    assert saved == {"mode": "own"}


def test_switch_to_owner_without_chrome_is_409_and_keeps_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The owner's Chrome data directory is under HOME; an empty HOME has
    # no Chrome to attach to, on any machine this test runs on.
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    app, auth = _app(tmp_path)

    async def run() -> None:
        async with _client(app) as client:
            response = await client.put("/v1/browser/mode", headers=auth, json={"mode": "owner"})
            assert response.status_code == 409
            assert "Chrome is not running" in response.json()["detail"]
            current = await client.get("/v1/browser/mode", headers=auth)
            assert current.json() == {"mode": "own"}

    asyncio.run(run())


def test_mode_route_is_not_on_the_phone_listener(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)
    tail = cast(FastAPI, app.state.tailnet_app)

    async def run() -> None:
        async with _client(tail) as client:
            response = await client.get("/v1/browser/mode", headers=auth)
            assert response.status_code == 404

    asyncio.run(run())


def test_mode_route_refuses_an_unknown_mode(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)

    async def run() -> None:
        async with _client(app) as client:
            response = await client.put("/v1/browser/mode", headers=auth, json={"mode": "sideways"})
            assert response.status_code == 422

    asyncio.run(run())
