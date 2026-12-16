"""The Mac-only sign-in window and fail-closed legacy Chrome import route."""

import asyncio
import os
import threading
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
from maxd.browser.profile import MaxProfileHeldError
from maxd.browser.profile.holder import profile_holder_pid
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.waits import HANG_GUARD_SECONDS


class _FakeSession:
    """The runs' session, recording that profile work closed it."""

    def __init__(self) -> None:
        self.closed = 0
        self.started = 0
        self.is_started = True
        self.active_run_id: str | None = None

    def active_run(self) -> str | None:
        return self.active_run_id

    async def close(self) -> None:
        self.closed += 1
        self.is_started = False

    async def start(self) -> None:
        self.started += 1
        self.is_started = True

    def has_page(self, run_id: str) -> bool:
        return False


def _client(
    tmp_path: Path,
    *,
    active_run: str | None = None,
    lesson_open: bool = False,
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

    def opener(user_data_dir: Path, url: str | None) -> int:
        opened.append((user_data_dir, url))
        return 4242

    app = FastAPI()
    router = APIRouter()
    actions = BrowserProfileActions(
        browser,
        max_dir,
        opener=opener,
        lesson_open=lambda: lesson_open,
        # The window's Chrome holds the profile as soon as it starts.
        holder=lambda _: 4242,
    )
    register_browser_profile(router, actions)
    app.include_router(router)
    app.state.browser = browser
    app.state.actions = actions
    return cast(httpx.Client, TestClient(app)), session, opened


def test_sign_in_import_refuses_before_profile_work(tmp_path: Path) -> None:
    """Task 855: zero readable sign-ins used to count as a successful replacement."""
    client, session, opened = _client(tmp_path)

    response = client.post("/v1/browser/import-chrome", json={"source_profile": "fixture"})

    assert response.status_code == 409
    assert response.json() == {
        "detail": {
            "code": "chrome_sign_in_import_unavailable",
            "error": (
                "Chrome sign-ins can't be imported. Choose Open sign-in window "
                "to sign in directly in Max's browser."
            ),
        }
    }
    assert session.closed == 0
    assert opened == []
    assert not (tmp_path / "data" / "chrome-profile").exists()


def test_refused_sign_in_import_preserves_the_existing_profile(tmp_path: Path) -> None:
    """Task 855: counting after replacement could discard Max's existing profile."""
    fixture = tmp_path / "data" / "chrome-profile" / "existing-fixture"
    fixture.parent.mkdir(parents=True)
    fixture.write_bytes(b"existing test state")
    client, session, opened = _client(tmp_path)

    response = client.post("/v1/browser/import-chrome", json={})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "chrome_sign_in_import_unavailable"
    assert list(fixture.parent.iterdir()) == [fixture]
    assert fixture.read_bytes() == b"existing test state"
    assert session.closed == 0
    assert opened == []


def test_sign_in_window_opens_after_closing_the_session(tmp_path: Path) -> None:
    client, session, opened = _client(tmp_path)

    response = client.post("/v1/browser/sign-in-window", json={"url": "https://example.com/login"})

    assert response.status_code == 200
    assert response.json() == {"opened": True, "reason": None}
    assert session.closed == 1
    assert opened == [(tmp_path / "data" / "chrome-profile", "https://example.com/login")]


def test_sign_in_window_refuses_a_non_http_url(tmp_path: Path) -> None:
    client, _, opened = _client(tmp_path)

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


def test_sign_in_window_refuses_while_a_run_uses_the_browser(tmp_path: Path) -> None:
    """Found in the task 555 review: the sign-in window closed a run's page."""
    client, session, opened = _client(tmp_path, active_run="run-a")

    response = client.post("/v1/browser/sign-in-window", json={})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "browser_in_use"
    assert "using the browser for a task" in response.json()["detail"]["error"]
    assert session.closed == 0
    assert opened == []


def test_profile_work_refuses_while_the_owner_erase_runs(tmp_path: Path) -> None:
    """PR #418: profile work must not start Chrome while erase removes its profile."""
    client, session, opened = _client(tmp_path)
    browser = cast(BrowserService, client.app.state.browser)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]

    with browser.erase_gate.held():
        response = client.post("/v1/browser/sign-in-window", json={})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "browser_erasing"
    assert session.closed == 0
    assert opened == []


def test_only_the_mac_imports_or_opens_a_sign_in_window(tmp_path: Path) -> None:
    """PR #418: paired-device credentials must not open either Mac-only route."""
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    phone = DeviceTokenStore(settings.database_path).create_device_token("phone")
    client = cast(httpx.Client, TestClient(app))
    auth = {"X-Max-API": "3", "Authorization": f"Bearer {phone}"}

    for path in ("/v1/browser/import-chrome", "/v1/browser/sign-in-window"):
        response = client.post(path, json={}, headers=auth)
        assert response.status_code == 403, path


def test_profile_work_refuses_while_a_lesson_tab_is_open(tmp_path: Path) -> None:
    """Found in the PR #418 security review: ``profile_work`` checked run
    locks and run tabs only, so a sign-in window closed Chrome
    under an open browser lesson's tab (``tabs.py`` teach page).
    """
    client, session, opened = _client(tmp_path, lesson_open=True)

    response = client.post("/v1/browser/sign-in-window", json={})

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "browser_lesson_open"
    assert session.closed == 0
    assert opened == []


def test_no_browser_action_launches_before_the_window_holds_the_profile(
    tmp_path: Path,
) -> None:
    """Found in the PR #418 security review: ``profile_work`` released the
    lifecycle lock as soon as ``Popen`` returned, before the window's Chrome
    wrote ``SingletonLock``, so a browser action in that gap launched the
    runs' Chrome on the same profile. The route now keeps the lock until the
    holder reports the window's pid, and the action is then refused.
    """
    max_dir = tmp_path / "data" / "chrome-profile"
    session = _FakeSession()
    browser = BrowserService(
        BrowserConfig(max_dir, tmp_path / "runs"),
        cast(ChromeSession, session),
        HANDOFF_KEEP_SECONDS,
    )
    polled = threading.Event()

    def holder(user_data_dir: Path) -> int | None:
        polled.set()
        return profile_holder_pid(user_data_dir)

    actions = BrowserProfileActions(
        browser,
        max_dir,
        lesson_open=lambda: False,
        opener=lambda _dir, _url: os.getpid(),
        holder=holder,
        window_hold_timeout_seconds=HANG_GUARD_SECONDS,
        window_hold_poll_seconds=0.01,
    )
    app = FastAPI()
    register_browser_profile(router := APIRouter(), actions)
    app.include_router(router)

    async def check() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://local.test") as client:
            route = asyncio.create_task(client.post("/v1/browser/sign-in-window", json={}))
            assert await asyncio.to_thread(polled.wait, HANG_GUARD_SECONDS)
            launch = asyncio.create_task(browser.session())
            polled.clear()
            # The route polls again with the launch waiting: the lock is held.
            assert await asyncio.to_thread(polled.wait, HANG_GUARD_SECONDS)
            assert not launch.done()
            assert session.started == 0
            # The window's Chrome takes the profile.
            max_dir.mkdir(parents=True, exist_ok=True)
            (max_dir / "SingletonLock").symlink_to(f"testhost-{os.getpid()}")
            response = await route
            assert response.status_code == 200
            with pytest.raises(MaxProfileHeldError):
                await launch
        assert session.started == 0

    asyncio.run(check())


def test_a_window_that_never_holds_the_profile_frees_the_browser(tmp_path: Path) -> None:
    """The wait for the window's lock is bounded (PR #418 review): a window
    that failed to start never holds the profile, and the browser is freed.
    The answer must not claim it opened (PR #418 follow-up): it reports
    ``opened=false`` with the named reason ``window_hold_timeout``."""
    client, _, _ = _client(tmp_path)
    browser = cast(BrowserService, client.app.state.browser)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
    actions = cast(BrowserProfileActions, client.app.state.actions)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
    app = FastAPI()

    def never_held(user_data_dir: Path) -> int | None:
        return None

    register_browser_profile(
        router := APIRouter(),
        replace(actions, holder=never_held, window_hold_timeout_seconds=0.01),
    )
    app.include_router(router)

    response = cast(httpx.Client, TestClient(app)).post("/v1/browser/sign-in-window", json={})

    assert response.status_code == 200
    assert response.json() == {"opened": False, "reason": "window_hold_timeout"}
    assert not browser._lifecycle.locked()  # pyright: ignore[reportPrivateUsage]


def test_a_cancelled_request_keeps_the_profile_lock_until_the_work_ends(
    tmp_path: Path,
) -> None:
    """PR #418 follow-up: cancellation must wait for the window opener's thread."""
    client, _, _ = _client(tmp_path)
    browser = cast(BrowserService, client.app.state.browser)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
    actions = cast(BrowserProfileActions, client.app.state.actions)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
    started = threading.Event()
    release = threading.Event()
    finished: list[str] = []

    def opener(user_data_dir: Path, url: str | None) -> int:
        started.set()
        assert release.wait(HANG_GUARD_SECONDS)
        finished.append("open")
        return 4242

    app = FastAPI()
    register_browser_profile(router := APIRouter(), replace(actions, opener=opener))
    app.include_router(router)

    async def check() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://local.test") as http:
            request = asyncio.create_task(http.post("/v1/browser/sign-in-window", json={}))
            assert await asyncio.to_thread(started.wait, HANG_GUARD_SECONDS)
            request.cancel()
            try:
                # Let the cancellation land; the thread work is still
                # blocked, so the request cannot be done and the lock
                # must still be held.
                for _ in range(10):
                    await asyncio.sleep(0)
                assert not request.done()
                assert finished == []
                assert browser._lifecycle.locked()  # pyright: ignore[reportPrivateUsage]
                release.set()
                with pytest.raises(asyncio.CancelledError):
                    await request
            finally:
                release.set()
        assert finished == ["open"]
        assert not browser._lifecycle.locked()  # pyright: ignore[reportPrivateUsage]

    asyncio.run(check())


def test_a_cancelled_sign_in_keeps_the_lock_until_the_window_holds(
    tmp_path: Path,
) -> None:
    """Task 715: cancelling the sign-in request during the bounded wait
    for the window's Chrome to hold the profile freed the lifecycle lock
    at once, so a browser action could launch the runs' Chrome on the
    profile before the window's Chrome took it. The wait now runs to
    its end before the cancellation is answered."""
    client, _, _ = _client(tmp_path)
    browser = cast(BrowserService, client.app.state.browser)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
    actions = cast(BrowserProfileActions, client.app.state.actions)  # pyright: ignore[reportAttributeAccessIssue,reportUnknownMemberType]
    held = threading.Event()
    polled = threading.Event()

    def holder(user_data_dir: Path) -> int | None:
        polled.set()
        return 4242 if held.is_set() else None

    app = FastAPI()
    register_browser_profile(
        router := APIRouter(),
        replace(
            actions,
            holder=holder,
            window_hold_timeout_seconds=HANG_GUARD_SECONDS,
            window_hold_poll_seconds=0.01,
        ),
    )
    app.include_router(router)

    async def check() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://local.test") as http:
            request = asyncio.create_task(http.post("/v1/browser/sign-in-window", json={}))
            assert await asyncio.to_thread(polled.wait, HANG_GUARD_SECONDS)
            request.cancel()
            try:
                for _ in range(10):
                    await asyncio.sleep(0)
                assert not request.done()
                assert browser._lifecycle.locked()  # pyright: ignore[reportPrivateUsage]
                held.set()
                with pytest.raises(asyncio.CancelledError):
                    await request
            finally:
                held.set()
        assert not browser._lifecycle.locked()  # pyright: ignore[reportPrivateUsage]

    asyncio.run(check())
