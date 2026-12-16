"""Unit tests: a hung page cannot hold the session or hub lock (task 745).

Found by dot's audit of main d7a237a5 (msg 6878, finding 1): decoration,
settling and probes waited without a bound while holding locks other
chats and shutdown need.
"""

import asyncio
from typing import cast

import pytest
from playwright.async_api import CDPSession, Frame, Locator, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.act import (
    _point_cursor,  # pyright: ignore[reportPrivateUsage]  # the bounded box read lives only here
)
from maxd.browser.driver.check_scan import frame_offset
from maxd.browser.driver.settle import SETTLE_MAX_MS, SETTLE_QUIET_MS, wait_dom_quiet
from maxd.browser.driver.types import Step
from maxd.live.browser_cdp import CDP_TIMEOUT_SECONDS, cdp_call, cdp_send
from support.virtual_clock import LoopTime, run_on_virtual_clock


class _HungPage:
    async def evaluate(self, script: str, arg: object = None) -> bool:
        await asyncio.sleep(30)
        return True

    async def wait_for_load_state(self, state: str, timeout: float | None = None) -> None:
        raise AssertionError("a hung page is not retried")


def test_settling_a_hung_page_gives_up_within_its_cap() -> None:
    async def run() -> None:
        started = LoopTime.monotonic()
        settled = await wait_dom_quiet(
            cast(Page, _HungPage()), SETTLE_QUIET_MS, SETTLE_MAX_MS, 5_000
        )
        assert not settled
        # The cap plus IPC slack, never the page's own 30 seconds.
        assert LoopTime.monotonic() - started <= (SETTLE_MAX_MS + 250) / 1000

    run_on_virtual_clock(run())


class _BoxLocator:
    def __init__(self) -> None:
        self.timeout: float | None = None

    async def bounding_box(self, timeout: float | None = None) -> dict[str, float]:
        self.timeout = timeout
        return {"x": 10.0, "y": 20.0, "width": 30.0, "height": 40.0}


class _Cursor:
    def __init__(self) -> None:
        self.moves: list[tuple[float, float, str]] = []

    async def move(self, page: Page, x: float, y: float, label: str) -> None:
        self.moves.append((x, y, label))

    async def ripple(self, page: Page) -> None:
        pass


def test_pointing_the_cursor_bounds_the_box_read() -> None:
    async def run() -> None:
        locator = _BoxLocator()
        cursor = _Cursor()
        await _point_cursor(
            cast(Page, object()),
            Step(action="click", ref="e1"),
            cast(Locator, locator),
            cursor,
        )
        # timeout=0 disables Playwright's limit; decoration gets a short one.
        assert locator.timeout == 250
        assert cursor.moves == [(25.0, 40.0, "click")]

    asyncio.run(run())


class _HungElement:
    async def bounding_box(self) -> dict[str, float]:
        await asyncio.sleep(30)
        return {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0}

    async def evaluate(self, script: str) -> list[float]:
        return [0.0, 0.0, 1.0, 1.0]


class _ChildFrame:
    def __init__(self, parent: object) -> None:
        self.parent_frame = parent

    async def frame_element(self) -> _HungElement:
        return _HungElement()


def test_a_hung_frame_box_read_times_out() -> None:
    async def run() -> None:
        started = LoopTime.monotonic()
        with pytest.raises(TimeoutError):
            await frame_offset(cast(Frame, _ChildFrame(object())))
        assert LoopTime.monotonic() - started <= 2.0

    run_on_virtual_clock(run())


class _HungCdp:
    async def send(self, method: str, params: dict[str, object]) -> dict[str, object]:
        await asyncio.sleep(30)
        return {}


def test_a_hung_cdp_call_fails_as_a_playwright_error_within_its_bound() -> None:
    async def run() -> None:
        started = LoopTime.monotonic()
        with pytest.raises(PlaywrightError, match="timed out"):
            await cdp_send(cast(CDPSession, _HungCdp()), "Page.getLayoutMetrics", {})
        assert LoopTime.monotonic() - started == pytest.approx(CDP_TIMEOUT_SECONDS)
        with pytest.raises(PlaywrightError, match="timed out"):
            await cdp_call(cast(CDPSession, _HungCdp()), "Page.getFrameTree", {})

    run_on_virtual_clock(run())
