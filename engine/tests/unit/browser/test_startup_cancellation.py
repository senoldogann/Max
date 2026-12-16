"""Unit tests: cancelling a browser startup leaves nothing untracked."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import BrowserContext, Page, Playwright

from maxd.browser.driver import launch as launch_module
from maxd.browser.driver import session_lifecycle as session_lifecycle_module
from maxd.browser.driver.read import open_background_page
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import BrowserConfig
from support.waits import HANG_GUARD_SECONDS


class _FakeContext:
    def __init__(self) -> None:
        self.pages: list[Page] = []
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class _FakePlaywright:
    def __init__(self) -> None:
        self.stopped = False

    async def stop(self) -> None:
        self.stopped = True


def _config(tmp_path: Path) -> BrowserConfig:
    return BrowserConfig(profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs")


def test_cancelling_startup_before_adoption_closes_both_handles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dot's audit (task 724, finding 2): cancellation landed while
    startup was between launching Chrome and adopting its handles,
    so a later ``close()`` closed neither and Chrome kept the
    profile. The partly started session must clean up as it unwinds."""

    async def run() -> None:
        context, playwright = _FakeContext(), _FakePlaywright()

        async def launch(config: BrowserConfig) -> tuple[Playwright, BrowserContext]:
            return cast(Playwright, playwright), cast(BrowserContext, context)

        monkeypatch.setattr(session_lifecycle_module, "launch_context", launch)
        session = ChromeSession(_config(tmp_path))
        entered, release = asyncio.Event(), asyncio.Event()

        async def close_left(ctx: BrowserContext) -> None:
            entered.set()
            await release.wait()

        monkeypatch.setattr(session._ledger, "close_left", close_left)  # pyright: ignore[reportPrivateUsage]
        starting = asyncio.create_task(session.start())
        await asyncio.wait_for(entered.wait(), HANG_GUARD_SECONDS)
        starting.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(starting, HANG_GUARD_SECONDS)
        assert context.closed
        assert playwright.stopped
        assert session._context is None  # pyright: ignore[reportPrivateUsage]
        assert session._playwright is None  # pyright: ignore[reportPrivateUsage]

    asyncio.run(run())


def test_cancelling_the_driver_start_stops_the_driver_it_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """dot's audit (task 724, finding 2): cancellation during the
    Playwright driver start lost the driver handle entirely, so the
    driver process it had just started was never stopped."""

    async def run() -> None:
        playwright = _FakePlaywright()
        entered, release = asyncio.Event(), asyncio.Event()

        class _Manager:
            async def start(self) -> Playwright:
                entered.set()
                await release.wait()
                return cast(Playwright, playwright)

        monkeypatch.setattr(launch_module, "async_playwright", lambda: _Manager())
        launching = asyncio.create_task(launch_module.launch_context(_config(tmp_path)))
        await asyncio.wait_for(entered.wait(), HANG_GUARD_SECONDS)
        launching.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(launching, HANG_GUARD_SECONDS)
        assert playwright.stopped

    asyncio.run(run())


class _TargetCDP:
    """A browser CDP session whose create/detach can be held open."""

    def __init__(self, hold_create: bool = False, hold_detach: bool = False) -> None:
        self.hold_create = hold_create
        self.hold_detach = hold_detach
        self.create_entered = asyncio.Event()
        self.create_release = asyncio.Event()
        self.detach_entered = asyncio.Event()
        self.detach_release = asyncio.Event()
        self.closed_targets: list[str] = []
        self.detached = 0

    async def send(self, method: str, params: dict[str, object]) -> dict[str, object]:
        if method == "Target.createTarget":
            self.create_entered.set()
            if self.hold_create:
                await self.create_release.wait()
            return {"targetId": "target-1"}
        if method == "Target.closeTarget":
            self.closed_targets.append(cast(str, params["targetId"]))
        return {}

    async def detach(self) -> None:
        self.detach_entered.set()
        if self.hold_detach:
            await self.detach_release.wait()
        self.detached += 1


class _TargetContext:
    def __init__(self, cdp: _TargetCDP) -> None:
        self.browser = self
        self._cdp = cdp
        self.listeners: dict[str, Callable[[Page], None]] = {}

    async def new_browser_cdp_session(self) -> _TargetCDP:
        return self._cdp

    def on(self, name: str, callback: Callable[[Page], None]) -> None:
        self.listeners[name] = callback

    def remove_listener(self, name: str, callback: Callable[[Page], None]) -> None:
        self.listeners.pop(name, None)


def test_cancelling_a_tab_create_closes_the_target_it_created() -> None:
    """dot's audit (task 724, finding 2): cancellation landed before
    the created target's id was recorded, so the tab Chrome had
    just opened stayed behind untracked."""

    async def run() -> None:
        cdp = _TargetCDP(hold_create=True)
        context = _TargetContext(cdp)
        opening = asyncio.create_task(open_background_page(cast(BrowserContext, context), 5000))
        await asyncio.wait_for(cdp.create_entered.wait(), HANG_GUARD_SECONDS)
        opening.cancel()
        cdp.create_release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(opening, HANG_GUARD_SECONDS)
        assert cdp.closed_targets == ["target-1"]

    asyncio.run(run())


def test_cancelling_the_create_detach_still_closes_the_target() -> None:
    """dot's audit (task 724, finding 2): the target id was recorded
    only after the creating session detached, so cancelling that
    detach lost the id and left the tab untracked."""

    async def run() -> None:
        cdp = _TargetCDP(hold_detach=True)
        context = _TargetContext(cdp)
        opening = asyncio.create_task(open_background_page(cast(BrowserContext, context), 5000))
        await asyncio.wait_for(cdp.detach_entered.wait(), HANG_GUARD_SECONDS)
        opening.cancel()
        cdp.detach_release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(opening, HANG_GUARD_SECONDS)
        assert cdp.closed_targets == ["target-1"]

    asyncio.run(run())
