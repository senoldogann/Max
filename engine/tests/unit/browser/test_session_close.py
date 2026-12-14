"""Unit tests: ChromeSession close is bounded and context-direct (task 198)."""

import asyncio
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import BrowserContext, CDPSession, Page, Playwright

from maxd.browser.driver import shutdown as shutdown_module
from maxd.browser.driver.session import ChromeSession
from maxd.browser.driver.types import BrowserConfig
from support.virtual_clock import run_on_virtual_clock
from support.waits import HANG_GUARD_SECONDS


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


async def _close_duration(session: ChromeSession) -> float:
    """How long the close took on the virtual clock: its bounds, never the machine's load."""
    started = asyncio.get_running_loop().time()
    await session.close()
    return asyncio.get_running_loop().time() - started


def test_close_gives_up_on_a_wedged_context_and_still_stops_driver(tmp_path: Path) -> None:
    context, playwright = _FakeContext(hang=True), _FakePlaywright()
    session = _session(tmp_path, context, playwright)
    took = run_on_virtual_clock(_close_duration(session))
    assert took == pytest.approx(shutdown_module.CONTEXT_CLOSE_TIMEOUT_SECONDS)
    assert playwright.stopped


def test_close_gives_up_on_a_wedged_driver_stop(tmp_path: Path) -> None:
    context, playwright = _FakeContext(), _FakePlaywright(hang=True)
    session = _session(tmp_path, context, playwright)
    took = run_on_virtual_clock(_close_duration(session))
    assert took == pytest.approx(shutdown_module.DRIVER_STOP_TIMEOUT_SECONDS)
    assert context.closed


class _HeldContext(_FakeContext):
    """A context whose close blocks until released, so it can be cancelled."""

    def __init__(self) -> None:
        super().__init__()
        self.entered_close = asyncio.Event()
        self.release_close = asyncio.Event()

    async def close(self) -> None:
        self.entered_close.set()
        await self.release_close.wait()
        self.closed = True


def test_cancelled_close_still_stops_the_driver(tmp_path: Path) -> None:
    """The bug (task 502, found by the review of task 468): _close
    awaited the context close and then the driver stop after both
    references were already None, so cancelling during the context
    close skipped the stop and the driver process stayed for the life
    of the engine. Fails on the base: the task is done after the
    first cancel and the driver is never stopped."""

    async def run() -> None:
        context, playwright = _HeldContext(), _FakePlaywright()
        session = _session(tmp_path, context, playwright)
        closing = asyncio.create_task(session.close())
        await asyncio.wait_for(context.entered_close.wait(), HANG_GUARD_SECONDS)
        for _ in range(2):
            closing.cancel()
            # Queued behind the closing task's next step: the
            # cancellation is delivered before this resumes.
            yielded = asyncio.Event()
            asyncio.get_running_loop().call_soon(yielded.set)
            await asyncio.wait_for(yielded.wait(), HANG_GUARD_SECONDS)
            assert not closing.done()
        context.release_close.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(closing, HANG_GUARD_SECONDS)
        assert closing.cancelling() == 2
        assert context.closed
        assert playwright.stopped

    asyncio.run(run())


class _HeldCdp:
    """A browser CDP session whose detach blocks until released."""

    def __init__(self) -> None:
        self.entered_detach = asyncio.Event()
        self.release_detach = asyncio.Event()
        self.detached = False

    async def detach(self) -> None:
        self.entered_detach.set()
        await self.release_detach.wait()
        self.detached = True


def test_cancelled_close_still_closes_context_and_stops_driver(tmp_path: Path) -> None:
    """Task 502 on current main: the close sequence gained a ledger
    forget and a browser CDP detach ahead of the context close, all
    after the references were cleared, so cancelling during the
    detach skipped the context close and the driver stop. Fails on
    main: the task is done after the first cancel and neither runs."""

    async def run() -> None:
        context, playwright = _FakeContext(), _FakePlaywright()
        session = _session(tmp_path, context, playwright)
        cdp = _HeldCdp()
        session._browser_cdp = cast(CDPSession, cdp)  # pyright: ignore[reportPrivateUsage]
        closing = asyncio.create_task(session.close())
        await asyncio.wait_for(cdp.entered_detach.wait(), HANG_GUARD_SECONDS)
        for _ in range(2):
            closing.cancel()
            yielded = asyncio.Event()
            asyncio.get_running_loop().call_soon(yielded.set)
            await asyncio.wait_for(yielded.wait(), HANG_GUARD_SECONDS)
            assert not closing.done()
        cdp.release_detach.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(closing, HANG_GUARD_SECONDS)
        assert closing.cancelling() == 2
        assert cdp.detached
        assert context.closed
        assert playwright.stopped

    asyncio.run(run())
