"""Unit tests: reading every frame for a human check, under one budget."""

import asyncio
import time
from typing import cast

import pytest
from playwright.async_api import Frame, Page

from maxd.browser.driver import check_scan
from maxd.browser.driver.check_logic import check_from_finding, press_point
from maxd.browser.driver.check_scan import find_checks, frame_offset
from support.virtual_clock import LoopTime, run_on_virtual_clock


class _FakeElement:
    def __init__(self, box: dict[str, float] | None, inset: list[float]) -> None:
        self._box = box
        self._inset = inset

    async def bounding_box(self) -> dict[str, float] | None:
        return self._box

    async def evaluate(self, script: str) -> list[float]:
        return self._inset

    async def get_attribute(self, name: str) -> str | None:
        return None


_FLAT = _FakeElement(
    {"x": 0.0, "y": 0.0, "width": 300.0, "height": 200.0}, [0.0, 0.0, 300.0, 200.0]
)
_EMPTY: dict[str, object] = {"vw": 1280, "vh": 800, "findings": []}


class _FakeFrame:
    def __init__(
        self,
        parent: "_FakeFrame | None",
        url: str,
        element: _FakeElement,
        hang: bool,
        error: Exception | None,
    ) -> None:
        self.parent_frame = parent
        self.url = url
        self._element = element
        self._hang = hang
        self._error = error

    async def evaluate(self, script: str) -> dict[str, object]:
        if self._error is not None:
            raise self._error
        if self._hang:
            await asyncio.sleep(30)
        return _EMPTY

    async def frame_element(self) -> _FakeElement:
        return self._element


def _main() -> _FakeFrame:
    return _FakeFrame(None, "https://shop.example/", _FLAT, False, None)


def _child(main: _FakeFrame, url: str, hang: bool) -> _FakeFrame:
    return _FakeFrame(main, url, _FLAT, hang, None)


class _FakePage:
    def __init__(self, frames: list[_FakeFrame]) -> None:
        self.frames = frames
        self.main_frame = frames[0]


def _page(frames: list[_FakeFrame]) -> Page:
    return cast(Page, _FakePage(frames))


@pytest.fixture
def virtual_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """The scan's deadlines read the loop's virtual clock (see ``run_on_virtual_clock``)."""
    monkeypatch.setattr(check_scan, "time", LoopTime)


@pytest.mark.usefixtures("virtual_time")
def test_many_hanging_frames_finish_within_the_timeout_budget() -> None:
    async def run() -> None:
        main = _main()
        hanging = [_child(main, f"https://ads{n}.example/", True) for n in range(20)]
        timeout_s = 0.5
        started = LoopTime.monotonic()
        reading = await find_checks(_page([main, *hanging]), set(), started + timeout_s)
        # One budget for all twenty frames, not half a second each.
        assert LoopTime.monotonic() - started == pytest.approx(timeout_s)
        assert reading.checks == ()
        assert not reading.unreadable
        assert reading.viewport == {"width": 1280.0, "height": 800.0}

    run_on_virtual_clock(run())


@pytest.mark.usefixtures("virtual_time")
def test_a_hanging_widget_frame_is_unreadable_within_the_budget() -> None:
    async def run() -> None:
        main = _main()
        widget = _child(main, "https://www.google.com/recaptcha/api2/anchor", True)
        started = LoopTime.monotonic()
        reading = await find_checks(_page([main, widget]), set(), started + 0.5)
        assert LoopTime.monotonic() - started == pytest.approx(0.5)
        assert reading.unreadable

    run_on_virtual_clock(run())


def test_a_click_in_a_bordered_padded_iframe_lands_on_the_check() -> None:
    async def run() -> None:
        main = _main()
        # Border box at 100,50; 8 px border and 10/6 px padding put the
        # content box at 118,64. The check sits at 10,10 inside the frame
        # with a 20x20 box, so its centre is 138,84 in the main viewport.
        element = _FakeElement(
            {"x": 100.0, "y": 50.0, "width": 316.0, "height": 216.0},
            [18.0, 14.0, 316.0, 216.0],
        )
        frame = _FakeFrame(main, "https://shop.example/", element, False, None)
        offset = await frame_offset(cast(Frame, frame))
        assert offset == (118.0, 64.0)
        assert offset is not None
        check = check_from_finding(
            {"kind": "recaptcha", "role": "checkbox", "box": [10, 10, 20, 20], "text": ""},
            offset[0],
            offset[1],
        )
        assert check is not None
        x, y = press_point(check)
        assert abs(x - 138.0) <= 1.0
        assert abs(y - 84.0) <= 1.0

    asyncio.run(run())


def test_frame_offset_scales_the_inset_with_a_css_scaled_iframe() -> None:
    async def run() -> None:
        main = _main()
        element = _FakeElement(
            {"x": 100.0, "y": 50.0, "width": 632.0, "height": 432.0},
            [18.0, 14.0, 316.0, 216.0],
        )
        frame = _FakeFrame(main, "https://shop.example/", element, False, None)
        assert await frame_offset(cast(Frame, frame)) == (136.0, 78.0)

    asyncio.run(run())


@pytest.mark.usefixtures("virtual_time")
def test_a_frame_read_that_raises_leaves_no_read_running() -> None:
    async def run() -> None:
        main = _main()
        hanging = [_child(main, f"https://ads{n}.example/", True) for n in range(5)]
        broken = _FakeFrame(main, "https://shop.example/x", _FLAT, False, RuntimeError("bug"))
        before = asyncio.all_tasks()
        started = LoopTime.monotonic()
        with pytest.raises(RuntimeError, match="bug"):
            await find_checks(_page([main, *hanging, broken]), set(), started + 5.0)
        # The error comes as itself, at once, and the hanging reads are gone.
        assert LoopTime.monotonic() == started
        assert asyncio.all_tasks() == before

    run_on_virtual_clock(run())


def test_a_cancelled_read_cancels_every_frame_read() -> None:
    async def run() -> None:
        main = _main()
        hanging = [_child(main, f"https://ads{n}.example/", True) for n in range(5)]
        before = asyncio.all_tasks()
        read = asyncio.create_task(
            find_checks(_page([main, *hanging]), set(), time.monotonic() + 5.0)
        )
        await asyncio.sleep(0.05)
        read.cancel()
        with pytest.raises(asyncio.CancelledError):
            await read
        assert asyncio.all_tasks() == before

    asyncio.run(run())
