"""Unit tests: ChromeSession close is bounded and context-direct (task 198)."""

import asyncio
import time
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import BrowserContext, Page, Playwright

from maxd.browser.driver import session as session_module
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import BrowserConfig


class _FakePage:
    def __init__(self) -> None:
        self.closed = False

    def is_closed(self) -> bool:
        return self.closed

    async def close(self) -> None:
        self.closed = True


class _FakeContext:
    def __init__(self, hang: bool = False) -> None:
        self.pages: list[Page] = [cast(Page, _FakePage())]
        self.hang = hang
        self.closed = False

    async def close(self) -> None:
        if self.hang:
            await asyncio.sleep(60)
        self.closed = True


class _FakePlaywright:
    def __init__(self, hang: bool = False) -> None:
        self.hang = hang
        self.stopped = False

    async def stop(self) -> None:
        if self.hang:
            await asyncio.sleep(60)
        self.stopped = True


def _session(tmp_path: Path, context: _FakeContext, playwright: _FakePlaywright) -> ChromeSession:
    session = ChromeSession(
        BrowserConfig(profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs")
    )
    session._context = cast(BrowserContext, context)  # pyright: ignore[reportPrivateUsage]
    session._playwright = cast(Playwright, playwright)  # pyright: ignore[reportPrivateUsage]
    return session


def test_close_closes_context_directly_without_page_loop(tmp_path: Path) -> None:
    context, playwright = _FakeContext(), _FakePlaywright()
    session = _session(tmp_path, context, playwright)
    asyncio.run(session.close())
    assert context.closed
    assert playwright.stopped
    # The context close takes its pages with it; no per-page round trips.
    assert not cast(_FakePage, context.pages[0]).closed


def test_close_gives_up_on_a_wedged_context_and_still_stops_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_module, "CONTEXT_CLOSE_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(session_module, "DRIVER_STOP_TIMEOUT_SECONDS", 0.05)
    context, playwright = _FakeContext(hang=True), _FakePlaywright()
    session = _session(tmp_path, context, playwright)
    started = time.monotonic()
    asyncio.run(session.close())
    assert time.monotonic() - started < 1.0
    assert playwright.stopped


def test_close_gives_up_on_a_wedged_driver_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(session_module, "DRIVER_STOP_TIMEOUT_SECONDS", 0.05)
    context, playwright = _FakeContext(), _FakePlaywright(hang=True)
    session = _session(tmp_path, context, playwright)
    started = time.monotonic()
    asyncio.run(session.close())
    assert time.monotonic() - started < 1.0
    assert context.closed
