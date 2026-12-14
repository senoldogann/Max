"""Unit tests: page and target teardowns finish under cancellation (task 502)."""

import asyncio
from typing import cast

import pytest
from playwright.async_api import Browser, Page

from maxd.browser.driver.read import _close_target, close_pages  # pyright: ignore[reportPrivateUsage]
from support.virtual_clock import run_on_virtual_clock
from support.waits import HANG_GUARD_SECONDS


async def _yield_once() -> None:
    """Queue behind the tasks already scheduled: a cancel is delivered."""
    yielded = asyncio.Event()
    asyncio.get_running_loop().call_soon(yielded.set)
    await asyncio.wait_for(yielded.wait(), HANG_GUARD_SECONDS)


class _FakePage:
    def __init__(self) -> None:
        self.closed = False

    def is_closed(self) -> bool:
        return self.closed

    async def close(self) -> None:
        self.closed = True


class _HeldPage(_FakePage):
    """A page whose close blocks until released, so it can be cancelled."""

    def __init__(self) -> None:
        super().__init__()
        self.entered_close = asyncio.Event()
        self.release_close = asyncio.Event()

    async def close(self) -> None:
        self.entered_close.set()
        await self.release_close.wait()
        self.closed = True


class _HangingPage(_FakePage):
    async def close(self) -> None:
        await asyncio.sleep(60)
        self.closed = True


def test_cancelled_close_pages_still_closes_every_page() -> None:
    """The bug (task 502, found by the review of task 468): close_pages
    closed pages one by one after they were forgotten, so cancelling it
    part way left the remaining tabs open with no reference to them.
    Fails on the base: the task is done after the first cancel and the
    second page is never closed."""

    async def run() -> None:
        held, other = _HeldPage(), _FakePage()
        closing = asyncio.create_task(close_pages((cast(Page, held), cast(Page, other))))
        await asyncio.wait_for(held.entered_close.wait(), HANG_GUARD_SECONDS)
        closing.cancel()
        await _yield_once()
        assert not closing.done()
        closing.cancel()
        await _yield_once()
        assert not closing.done()
        held.release_close.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(closing, HANG_GUARD_SECONDS)
        assert closing.cancelling() == 2
        assert held.closed
        assert other.closed

    asyncio.run(run())


def test_close_pages_gives_up_on_a_page_that_never_answers() -> None:
    """Task 502: a page close that never answers is bounded (five
    seconds, like the context close), and the next page still closes.
    Fails on the base: the hanging page holds the close for its full
    sixty seconds."""

    async def run() -> float:
        hanging, other = _HangingPage(), _FakePage()
        started = asyncio.get_running_loop().time()
        await close_pages((cast(Page, hanging), cast(Page, other)))
        assert other.closed
        return asyncio.get_running_loop().time() - started

    assert run_on_virtual_clock(run()) == pytest.approx(5.0)


class _FakeTargetSession:
    """The browser CDP session _close_target sends on and detaches."""

    def __init__(self, hold_detach: bool = False) -> None:
        self.sent: list[tuple[str, dict[str, object]]] = []
        self.detached = False
        self.hold_detach = hold_detach
        self.entered_detach = asyncio.Event()
        self.release_detach = asyncio.Event()

    async def send(self, method: str, params: dict[str, object]) -> dict[str, object]:
        self.sent.append((method, params))
        return {}

    async def detach(self) -> None:
        self.entered_detach.set()
        if self.hold_detach:
            await self.release_detach.wait()
        self.detached = True


class _FakeBrowser:
    """A browser whose CDP session creation blocks until released."""

    def __init__(self, session: _FakeTargetSession, hang: bool = False) -> None:
        self.session = session
        self.hang = hang
        self.entered_create = asyncio.Event()
        self.release_create = asyncio.Event()

    async def new_browser_cdp_session(self) -> _FakeTargetSession:
        self.entered_create.set()
        if self.hang:
            await asyncio.sleep(60)
            return self.session
        await self.release_create.wait()
        return self.session


def test_cancelled_close_target_still_closes_and_detaches() -> None:
    """The bug (task 502, found by the review of task 468): _close_target
    awaited the CDP session creation before its try, so cancelling there
    left the session created and never detached, and a second cancel
    during the finally detach skipped that too. Fails on the base: the
    task is done after the first cancel, nothing is sent or detached."""

    async def run() -> None:
        session = _FakeTargetSession(hold_detach=True)
        browser = _FakeBrowser(session)
        closing = asyncio.create_task(_close_target(cast(Browser, browser), "target-1"))
        await asyncio.wait_for(browser.entered_create.wait(), HANG_GUARD_SECONDS)
        closing.cancel()
        await _yield_once()
        assert not closing.done()
        browser.release_create.set()
        await asyncio.wait_for(session.entered_detach.wait(), HANG_GUARD_SECONDS)
        closing.cancel()
        await _yield_once()
        assert not closing.done()
        session.release_detach.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(closing, HANG_GUARD_SECONDS)
        assert closing.cancelling() == 2
        assert session.sent == [("Target.closeTarget", {"targetId": "target-1"})]
        assert session.detached

    asyncio.run(run())


def test_close_target_gives_up_on_a_driver_that_never_answers() -> None:
    """Task 502: creating the CDP session is bounded (one second, like
    the driver stop), so a driver that never answers cannot stall the
    cleanup. Fails on the base: the creation holds for sixty seconds."""

    async def run() -> float:
        session = _FakeTargetSession()
        browser = _FakeBrowser(session, hang=True)
        started = asyncio.get_running_loop().time()
        await _close_target(cast(Browser, browser), "target-1")
        assert session.sent == []
        return asyncio.get_running_loop().time() - started

    assert run_on_virtual_clock(run()) == pytest.approx(1.0)
