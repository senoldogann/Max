"""Unit test: ChromeSession launch kwargs are exact (task 178, part D).

The ignored defaults stop Chrome announcing automation and drop
Playwright's mock-keychain switches, so the profile uses the real macOS
Keychain key (task 305). Asserting the whole kwargs dict means a later
stealth flag, script, or user-agent change added to the launch call fails
here instead of slipping in.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import BrowserContext, Page, Playwright

from maxd.browser.driver import launch as launch_module
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import BrowserConfig


class _FakePage:
    def on(self, event: str, handler: Callable[[Page], None]) -> None:
        assert event == "crash"

    def is_closed(self) -> bool:
        return False

    async def close(self) -> None:
        return None


class _FakeContext:
    def __init__(self) -> None:
        self.pages: list[Page] = [cast(Page, _FakePage())]
        self.closed = False

    async def grant_permissions(self, permissions: list[str]) -> None:
        raise AssertionError("no page may get clipboard or other permissions")

    async def close(self) -> None:
        self.closed = True


class _FakeChromium:
    def __init__(self, context: _FakeContext) -> None:
        self._context = context
        self.launch_kwargs: dict[str, object] | None = None

    async def launch_persistent_context(self, **kwargs: object) -> BrowserContext:
        self.launch_kwargs = kwargs
        return cast(BrowserContext, self._context)


class _FakePlaywright:
    def __init__(self, chromium: _FakeChromium) -> None:
        self.chromium = chromium
        self.stopped = False

    async def stop(self) -> None:
        self.stopped = True


class _FakePlaywrightManager:
    def __init__(self, playwright: _FakePlaywright) -> None:
        self._playwright = playwright

    async def start(self) -> Playwright:
        return cast(Playwright, self._playwright)


def test_launch_kwargs_are_exactly_the_production_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = _FakeContext()
    chromium = _FakeChromium(context)
    playwright = _FakePlaywright(chromium)
    monkeypatch.setattr(
        launch_module, "async_playwright", lambda: _FakePlaywrightManager(playwright)
    )
    profile_dir = tmp_path / "profile"

    async def run() -> None:
        session = ChromeSession(
            BrowserConfig(profile_dir=profile_dir, runs_dir=profile_dir.parent / "runs")
        )
        await session.start()
        await session.close()

    asyncio.run(run())

    assert chromium.launch_kwargs == {
        "user_data_dir": str(profile_dir),
        "channel": "chrome",
        "headless": False,
        "viewport": {"width": 1280, "height": 800},
        "accept_downloads": True,
        # Tests only: a local HTTPS fixture with a self-signed
        # certificate. Production never sets ignore_https_errors.
        "ignore_https_errors": False,
        "chromium_sandbox": True,
        "ignore_default_args": [
            "--enable-automation",
            "--use-mock-keychain",
            "--password-store=basic",
        ],
        "args": ["--hide-crash-restore-bubble"],
    }
    assert context.closed
    assert playwright.stopped


def test_branded_chrome_drops_the_mock_keychain_flags() -> None:
    assert launch_module.ignored_default_args("chrome") == [
        "--enable-automation",
        "--use-mock-keychain",
        "--password-store=basic",
    ]


def test_bundled_chromium_keeps_the_mock_keychain() -> None:
    assert launch_module.ignored_default_args(None) == ["--enable-automation"]


def test_back_forward_cache_stays_off() -> None:
    """review-523-r1 NIT, found in review 523 r2: the pin checked ``--disable-features``,
    but Playwright turns the back/forward cache off with ``--disable-back-forward-cache``.
    A restored document brings no response, so going back would show a page with no
    known server; that default must stay, on every channel."""
    for channel in (None, "chrome"):
        ignored = launch_module.ignored_default_args(channel)
        assert not any("back-forward-cache" in arg or "disable-features" in arg for arg in ignored)
