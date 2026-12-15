"""The owner-started browser profile routes (task 555).

The import and sign-in routes close the runs' idle session, work on
the profile, and answer counts and names only — never cookie values.
While a run is using the browser they refuse instead of closing its
page under it (task 555 fix round, lead decision on PR #418). The
source directory, the readable counter and the window opener are
injected; the real ones read the owner's Chrome and branded Chrome.
"""

import asyncio
import os
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.browser_profile import BrowserProfileActions, register_browser_profile
from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.settings import Settings
from maxd.store import DeviceTokenStore


class _FakeSession:
    """The runs' session, recording that profile work closed it."""

    def __init__(self) -> None:
        self.closed = 0
        self.is_started = True
        self.active_run_id: str | None = None

    def active_run(self) -> str | None:
        return self.active_run_id

    async def close(self) -> None:
        self.closed += 1
        self.is_started = False

    def has_page(self, run_id: str) -> bool:
        return False


def _source(tmp_path: Path) -> Path:
    source = tmp_path / "chrome"
    profile = source / "Default"
    profile.mkdir(parents=True)
    connection = sqlite3.connect(profile / "Cookies")
    connection.execute("create table cookies (host_key text, value text)")
    connection.execute("insert into cookies values ('example.com', 'secret')")
    connection.commit()
    connection.close()
    storage = profile / "Local Storage"
    storage.mkdir()
    (storage / "data").write_bytes(b"storage")
    return source


def _client(
    tmp_path: Path, source: Path, *, active_run: str | None = None
) -> tuple[httpx.Client, _FakeSession, list[tuple[Path, str | None]]]:
    max_dir = tmp_path / "data" / "chrome-profile"
    session = _FakeSession()
    session.active_run_id = active_run
    browser = BrowserService(
        BrowserConfig(max_dir, tmp_path / "runs"),
        cast(ChromeSession, session),
        HANDOFF_KEEP_SECONDS,
    )
    opened: list[tuple[Path, str | None]] = []

    async def counter(user_data_dir: Path) -> int:
        assert (user_data_dir / "Default" / "Cookies").exists()
        return 7

    def opener(user_data_dir: Path, url: str | None) -> int:
        opened.append((user_data_dir, url))
        return 4242

    app = FastAPI()
    router = APIRouter()
    actions = BrowserProfileActions(
        browser,
        max_dir,
        source_user_data_dir=source,
        counter=counter,
        opener=opener,
    )
    register_browser_profile(router, actions)
    app.include_router(router)
    app.state.browser = browser
    app.state.actions = actions
    return cast(httpx.Client, TestClient(app)), session, opened


def test_import_answers_the_readable_count(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client, session, _ = _client(tmp_path, _source(tmp_path))

    with caplog.at_level("DEBUG"):
        response = client.post("/v1/browser/import-chrome", json={})

    assert response.status_code == 200
    body = response.json()
    assert body["source_profile"] == "Default"
    assert body["readable_cookies"] == 7
    assert body["local_storage_bytes"] == len(b"storage")
    assert [file["name"] for file in body["copied"]] == ["Cookies"]
    assert "secret" not in response.text
    # No log line, message or structured field carries a cookie value
    # (rebuild of PR #418 on main, check of the import's log output).
    assert any(record.getMessage() == "chrome_import_done" for record in caplog.records)
    assert all("secret" not in repr(vars(record)) for record in caplog.records)
    assert session.closed == 1


def test_import_refuses_while_chrome_runs(tmp_path: Path) -> None:
    source = _source(tmp_path)
    (source / "SingletonLock").symlink_to(f"testhost-{os.getpid()}")
    client, _, _ = _client(tmp_path, source)

    response = client.post("/v1/browser/import-chrome", json={"source_profile": "Default"})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "chrome_running"
    assert "quit Chrome" in response.json()["detail"]["error"]


def test_import_without_cookies_is_404(tmp_path: Path) -> None:
    source = tmp_path / "chrome"
    (source / "Default").mkdir(parents=True)
    client, _, _ = _client(tmp_path, source)

    response = client.post("/v1/browser/import-chrome", json={})

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "cookies_not_found"


def test_import_refuses_a_traversing_profile(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path, _source(tmp_path))

    response = client.post("/v1/browser/import-chrome", json={"source_profile": "../Default"})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_source_profile"


def test_sign_in_window_opens_after_closing_the_session(tmp_path: Path) -> None:
    client, session, opened = _client(tmp_path, _source(tmp_path))

    response = client.post("/v1/browser/sign-in-window", json={"url": "https://example.com/login"})

    assert response.status_code == 200
    assert response.json() == {"opened": True}
    assert session.closed == 1
    assert opened == [(tmp_path / "data" / "chrome-profile", "https://example.com/login")]


def test_sign_in_window_refuses_a_non_http_url(tmp_path: Path) -> None:
    client, _, opened = _client(tmp_path, _source(tmp_path))

    response = client.post("/v1/browser/sign-in-window", json={"url": "file:///etc/passwd"})

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_sign_in_url"
    assert opened == []


def test_routes_need_the_device_token_and_the_feature_is_listed(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture mac")
    client = cast(httpx.Client, TestClient(app))
    auth = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}

    assert client.post("/v1/browser/import-chrome", json={}).status_code == 401
    assert client.post("/v1/browser/sign-in-window", json={}).status_code == 401
    version = client.get("/v1/version", headers=auth)
    assert version.status_code == 200
    assert "chrome_sign_in_import" in version.json()["features"]


def test_import_refuses_while_a_run_uses_the_browser(tmp_path: Path) -> None:
    """Found in the task 555 review: the import closed a run's page under it."""
    client, session, _ = _client(tmp_path, _source(tmp_path), active_run="run-a")

    response = client.post("/v1/browser/import-chrome", json={})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "browser_in_use"
    assert "using the browser for a task" in response.json()["detail"]["error"]
    assert session.closed == 0
    assert not (tmp_path / "data" / "chrome-profile" / "Default" / "Cookies").exists()


def test_sign_in_window_refuses_while_a_run_uses_the_browser(tmp_path: Path) -> None:
    """Found in the task 555 review: the sign-in window closed a run's page."""
    client, session, opened = _client(tmp_path, _source(tmp_path), active_run="run-a")

    response = client.post("/v1/browser/sign-in-window", json={})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "browser_in_use"
    assert "using the browser for a task" in response.json()["detail"]["error"]
    assert session.closed == 0
    assert opened == []


def test_profile_work_refuses_while_the_owner_erase_runs(tmp_path: Path) -> None:
    """Found in the PR #418 security review, after merging main's erase
    (recheck-386-r2): ``session()`` refused to launch Chrome while the erase
    gate was up, but the import and the sign-in window did not, so either
    could write the owner's Chrome sign-ins into the profile the erase was
    removing, or open a detached Chrome on it.
    """
    client, session, opened = _client(tmp_path, _source(tmp_path))
    browser = cast(BrowserService, client.app.state.browser)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]

    with browser.erase_gate.held():
        imported = client.post("/v1/browser/import-chrome", json={})
        window = client.post("/v1/browser/sign-in-window", json={})

    for response in (imported, window):
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "browser_erasing"
    assert session.closed == 0
    assert opened == []
    assert not (tmp_path / "data" / "chrome-profile" / "Default" / "Cookies").exists()


def test_a_count_that_never_answers_frees_the_browser(tmp_path: Path) -> None:
    """Found in the PR #418 security review: the readable count opens the
    profile in Chrome, where macOS may ask for the Keychain key; with no
    bound, a prompt nobody answers kept the browser's lifecycle lock held,
    so every run's browser action waited on it for good.
    """
    client, _, _ = _client(tmp_path, _source(tmp_path))
    browser = cast(BrowserService, client.app.state.browser)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
    actions = cast(BrowserProfileActions, client.app.state.actions)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]

    async def never(user_data_dir: Path) -> int:
        await asyncio.Event().wait()
        return 0

    register_browser_profile(
        router := APIRouter(),
        replace(actions, counter=never, count_timeout_seconds=0.01),
    )
    app = FastAPI()
    app.include_router(router)
    response = cast(httpx.Client, TestClient(app)).post("/v1/browser/import-chrome", json={})

    assert response.status_code == 500
    assert response.json()["detail"]["code"] == "readable_count_failed"
    assert not browser._lifecycle.locked()  # pyright: ignore[reportPrivateUsage]


def test_only_the_mac_imports_or_opens_a_sign_in_window(tmp_path: Path) -> None:
    """Found in the PR #418 security review: browser lessons need the Mac's
    own token (``require_local_device``), but the import and the sign-in
    window answered any paired phone, so a phone's token alone could copy
    the owner's Chrome sign-ins into the profile runs drive, or open a
    window on the Mac.
    """
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    phone = DeviceTokenStore(settings.database_path).create_device_token("phone")
    client = cast(httpx.Client, TestClient(app))
    auth = {"X-Max-API": "3", "Authorization": f"Bearer {phone}"}

    for path in ("/v1/browser/import-chrome", "/v1/browser/sign-in-window"):
        response = client.post(path, json={}, headers=auth)
        assert response.status_code == 403, path
