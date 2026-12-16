"""Browser profile HTTP routes: local only, persisted, one in use (task 556)."""

import asyncio
import json
from pathlib import Path
from typing import cast

import httpx
from fastapi import FastAPI

from maxd.api import create_app
from maxd.browser.service import BrowserService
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


def test_profiles_default_incognito_add_switch_and_zoom(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)

    async def run() -> None:
        async with _client(app) as client:
            response = await client.get("/v1/browser/profiles", headers=auth)
            assert response.status_code == 200
            assert response.json() == {
                "profiles": [
                    {"name": "default", "kind": "default", "zoom_percent": 100, "in_use": True},
                    {
                        "name": "incognito",
                        "kind": "incognito",
                        "zoom_percent": 100,
                        "in_use": False,
                    },
                ],
                "in_use": "default",
            }
            response = await client.post(
                "/v1/browser/profiles", headers=auth, json={"name": "Work"}
            )
            assert response.status_code == 201
            assert (tmp_path / "chrome-profiles" / "Work").is_dir()
            response = await client.put(
                "/v1/browser/profiles/Work/zoom", headers=auth, json={"percent": 125}
            )
            assert response.status_code == 200
            response = await client.put(
                "/v1/browser/profiles/in-use", headers=auth, json={"name": "Work"}
            )
            assert response.status_code == 200
            body = response.json()
            assert body["in_use"] == "Work"
            work = next(p for p in body["profiles"] if p["name"] == "Work")
            assert work == {"name": "Work", "kind": "added", "zoom_percent": 125, "in_use": True}

    asyncio.run(run())
    saved = json.loads((tmp_path / "browser-profiles.json").read_text(encoding="utf-8"))
    assert saved == {"profile": "Work", "zoom": {"Work": 125}}


def test_profile_refusals(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)

    async def run() -> None:
        async with _client(app) as client:
            # Reserved and unusable names conflict; nothing is created.
            for name in ("default", "incognito", "../escape"):
                response = await client.post(
                    "/v1/browser/profiles", headers=auth, json={"name": name}
                )
                assert response.status_code == 409, name
            response = await client.put(
                "/v1/browser/profiles/in-use", headers=auth, json={"name": "nope"}
            )
            assert response.status_code == 404
            response = await client.put(
                "/v1/browser/profiles/nope/zoom", headers=auth, json={"percent": 125}
            )
            assert response.status_code == 404
            response = await client.put(
                "/v1/browser/profiles/default/zoom", headers=auth, json={"percent": 10}
            )
            assert response.status_code == 422
            # Default and Incognito stay; the profile in use stays.
            for name in ("default", "incognito"):
                response = await client.delete(f"/v1/browser/profiles/{name}", headers=auth)
                assert response.status_code == 409, name
            await client.post("/v1/browser/profiles", headers=auth, json={"name": "Work"})
            await client.put("/v1/browser/profiles/in-use", headers=auth, json={"name": "Work"})
            response = await client.delete("/v1/browser/profiles/Work", headers=auth)
            assert response.status_code == 409
            await client.put(
                "/v1/browser/profiles/in-use", headers=auth, json={"name": "incognito"}
            )
            response = await client.delete("/v1/browser/profiles/Work", headers=auth)
            assert response.status_code == 200
            assert response.json()["in_use"] == "incognito"
            assert not (tmp_path / "chrome-profiles" / "Work").exists()

    asyncio.run(run())


def test_profile_routes_are_not_on_the_phone_listener(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)
    tail = cast(FastAPI, app.state.tailnet_app)

    async def run() -> None:
        async with _client(tail) as client:
            response = await client.get("/v1/browser/profiles", headers=auth)
            assert response.status_code == 404

    asyncio.run(run())


def test_version_lists_the_browser_profiles_feature(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)

    async def run() -> None:
        async with _client(app) as client:
            response = await client.get("/v1/version", headers=auth)
            assert response.status_code == 200
            assert "browser_profiles" in response.json()["features"]

    asyncio.run(run())


def test_switching_profile_answers_409_while_a_run_uses_the_browser(tmp_path: Path) -> None:
    """Found in the task 556 review: the switch closed Chrome under a run.

    While a run's browser action is in flight the route answers 409 and
    the profile in use stays; after the run lets go the switch works.
    """
    app, auth = _app(tmp_path)
    browser = cast(BrowserService, app.state.browser)

    async def run() -> None:
        async with _client(app) as client:
            await client.post("/v1/browser/profiles", headers=auth, json={"name": "Work"})
            async with browser.actions("run-a"):
                response = await client.put(
                    "/v1/browser/profiles/in-use", headers=auth, json={"name": "Work"}
                )
                assert response.status_code == 409
                response = await client.get("/v1/browser/profiles", headers=auth)
                assert response.json()["in_use"] == "default"
            response = await client.put(
                "/v1/browser/profiles/in-use", headers=auth, json={"name": "Work"}
            )
            assert response.status_code == 200
            assert response.json()["in_use"] == "Work"

    asyncio.run(run())
