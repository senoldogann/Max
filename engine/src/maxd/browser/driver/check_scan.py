"""Reading the page for a human check: probe every frame, poll until it
clears, and crop the check's own picture. No pressing here: the press and
the attempt loop live in ``check``.
"""

import asyncio
import base64
import re
import time
from collections.abc import Awaitable, Callable
from typing import cast

from playwright.async_api import CDPSession, Frame, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.check_logic import (
    Check,
    CheckBox,
    Reading,
    check_from_finding,
    checks_passed,
    reading_settled,
)
from maxd.browser.driver.check_probe import PROBE_SCRIPT

_PROBE_TIMEOUT_S = 2.0
_POLL_S = 0.12
_GONE_SETTLED_S = 0.45
_CROP_SCALE = 2.0
_CROP_MOST_PX = 1024

_WIDGET_URL: re.Pattern[str] = re.compile(
    r"hcaptcha\.com|recaptcha|challenges\.cloudflare\.com|turnstile", re.IGNORECASE
)


def _as_float(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return 0.0
    return float(value)


async def frame_offset(frame: Frame) -> tuple[float, float] | None:
    """Where a frame's own viewport sits in the main frame's, from the box of
    its ``<iframe>`` element; ``None`` for a frame that is not drawn."""
    if frame.parent_frame is None:
        return (0.0, 0.0)
    element = await frame.frame_element()
    box = await element.bounding_box()
    if box is None:
        return None
    return (box["x"], box["y"])


async def _widget_frame(frame: Frame, page: Page, watched: set[Frame]) -> bool:
    """Whether a frame that could not be read matters: the page itself, one
    that held a check, or one whose address says it is a widget. A frame
    whose navigation has not committed yet has no URL of its own, so its
    ``<iframe>`` element's ``src`` is read instead."""
    if frame is page.main_frame or frame in watched:
        return True
    url = frame.url
    if not url:
        try:
            element = await frame.frame_element()
            src = await element.get_attribute("src")
            url = src or ""
        except PlaywrightError:
            url = ""
    return _WIDGET_URL.search(url) is not None


async def find_checks(page: Page, watched: set[Frame] | None = None) -> Reading:
    """The checks in front of the page now, and the page's viewport in CSS
    pixels. ``watched`` holds the frames that showed a check earlier in the
    same call: a frame in it that cannot be read makes the reading
    ``unreadable`` as the main frame does."""
    held: set[Frame] = watched if watched is not None else set()
    readings: list[Check] = []
    viewport: dict[str, float] = {"width": 1280.0, "height": 800.0}
    unreadable: bool = False
    for frame in page.frames:
        try:
            raw: object = await asyncio.wait_for(frame.evaluate(PROBE_SCRIPT), _PROBE_TIMEOUT_S)
            offset: tuple[float, float] | None = await frame_offset(frame)
        except (PlaywrightError, TimeoutError):
            if await _widget_frame(frame, page, held):
                unreadable = True
            continue
        if not isinstance(raw, dict):
            unreadable = unreadable or await _widget_frame(frame, page, held)
            continue
        probe: dict[str, object] = cast(dict[str, object], raw)
        if offset is None:
            continue
        if frame is page.main_frame:
            viewport = {
                "width": _as_float(probe.get("vw")) or 1280.0,
                "height": _as_float(probe.get("vh")) or 800.0,
            }
        findings = probe.get("findings")
        items: list[object] = cast(list[object], findings) if isinstance(findings, list) else []
        for item in items:
            check = check_from_finding(item, *offset, frame=frame)
            if check is not None:
                readings.append(check)
                held.add(frame)
    return Reading(viewport, tuple(readings), unreadable)


async def poll_checks(page: Page, until: float, watched: set[Frame]) -> Reading:
    """Read the page again every ``_POLL_S`` until it says the check passed
    or ended, or ``until`` comes. A read that could not see a frame that
    matters is read again, never taken for an end."""
    reading: Reading = await find_checks(page, watched)
    while True:
        if checks_passed(reading.checks):
            return reading
        if reading_settled(reading):
            # A widget that is gone for a blink is a frame being rebuilt, not a check that passed.
            await asyncio.sleep(min(_GONE_SETTLED_S, max(0.0, until - time.monotonic())))
            reading = await find_checks(page, watched)
            if checks_passed(reading.checks) or reading_settled(reading):
                return reading
            continue
        left: float = until - time.monotonic()
        if left <= 0:
            return reading
        await asyncio.sleep(min(_POLL_S, left))
        reading = await find_checks(page, watched)


async def wait_cleared(page: Page, timeout_s: float) -> bool:
    """Wait for a check that is already working (Turnstile's, Cloudflare's) to clear itself."""
    reading: Reading = await poll_checks(page, time.monotonic() + timeout_s, set())
    return checks_passed(reading.checks) or reading_settled(reading)


async def _cdp_call(cdp: CDPSession, method: str, params: dict[str, object]) -> object:
    """Send one CDP command and return its result; Playwright types the params dict as unknown."""
    call = cast(
        Callable[[str, dict[str, object]], Awaitable[object]],
        getattr(cdp, "send"),  # noqa: B009 - typed access above
    )
    return await call(method, params)


def _page_origin(metrics: object) -> tuple[float, float]:
    """Where the visual viewport sits in the document, in CSS pixels, from
    ``Page.getLayoutMetrics``."""
    if not isinstance(metrics, dict):
        raise PlaywrightError("Page.getLayoutMetrics returned no metrics")
    visual = cast(dict[str, object], metrics).get("cssVisualViewport")
    if not isinstance(visual, dict):
        raise PlaywrightError("Page.getLayoutMetrics returned no cssVisualViewport")
    origin = cast(dict[str, object], visual)
    return (_as_float(origin.get("pageX")), _as_float(origin.get("pageY")))


async def crop_check(
    page: Page, box: CheckBox, viewport: dict[str, float]
) -> tuple[bytes, CheckBox] | None:
    """The check's own picture, twice its size, and the box it came from.

    ``box`` is in viewport pixels, but CDP clips in document pixels, so the
    clip is moved by where the visual viewport sits in the document."""
    width: float = viewport.get("width") or 1280.0
    height: float = viewport.get("height") or 800.0
    inside: CheckBox | None = box.clipped(width, height)
    if inside is None:
        return None
    scale: float = min(_CROP_SCALE, _CROP_MOST_PX / max(inside.width, inside.height, 1.0))
    try:
        cdp = await page.context.new_cdp_session(page)
        try:
            page_x, page_y = _page_origin(await _cdp_call(cdp, "Page.getLayoutMetrics", {}))
            result = await _cdp_call(
                cdp,
                "Page.captureScreenshot",
                {
                    "format": "jpeg",
                    "quality": 80,
                    "clip": {
                        "x": inside.x + page_x,
                        "y": inside.y + page_y,
                        "width": inside.width,
                        "height": inside.height,
                        "scale": scale,
                    },
                    "captureBeyondViewport": True,
                },
            )
        finally:
            await cdp.detach()
    except PlaywrightError:
        return None
    if not isinstance(result, dict):
        return None
    shot: dict[str, object] = cast(dict[str, object], result)
    data = shot.get("data")
    if not isinstance(data, str):
        return None
    try:
        return (base64.b64decode(data, validate=True), inside)
    except ValueError:
        return None
