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
# A read that starts just before its ``until`` may finish this far past
# it: cutting it at ``until`` would report a readable page as unreadable
# for want of a few milliseconds. It is a fixed overrun on an absolute
# time, so earlier attempts absorb it and the call ends within
# timeout_s + READ_GRACE_S.
READ_GRACE_S = 0.5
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


# Where a frame's content box sits inside its border box: the border
# (clientLeft/clientTop) plus the padding, in layout pixels, with the
# element's layout size so a CSS-scaled frame can be converted back.
_FRAME_INSET_SCRIPT = """element => {
    const style = getComputedStyle(element);
    return [
        (element.clientLeft || 0) + (parseFloat(style.paddingLeft) || 0),
        (element.clientTop || 0) + (parseFloat(style.paddingTop) || 0),
        element.offsetWidth || 0,
        element.offsetHeight || 0,
    ];
}"""


async def frame_offset(frame: Frame) -> tuple[float, float] | None:
    """Where a frame's own viewport sits in the main frame's: the content
    box of its ``<iframe>`` element, so a border or padding on the element
    does not shift the point; ``None`` for a frame that is not drawn."""
    if frame.parent_frame is None:
        return (0.0, 0.0)
    # Bounded here, not only by callers: the covering check reads offsets
    # with no deadline of its own, and a hung frame must not hold it
    # (task 745). The probe path's tighter deadline still wins.
    element = await asyncio.wait_for(frame.frame_element(), _PROBE_TIMEOUT_S)
    box = await asyncio.wait_for(element.bounding_box(), _PROBE_TIMEOUT_S)
    if box is None:
        return None
    inset: object = await asyncio.wait_for(element.evaluate(_FRAME_INSET_SCRIPT), _PROBE_TIMEOUT_S)
    if not isinstance(inset, list) or len(cast(list[object], inset)) != 4:
        # Read like the page's own metrics: a shape the script never returns
        # is an unreadable frame, not a frame at its border box.
        raise PlaywrightError(f"the frame inset script returned {inset!r}")
    left, top, layout_w, layout_h = (_as_float(value) for value in cast(list[object], inset))
    scale_x = box["width"] / layout_w if layout_w else 1.0
    scale_y = box["height"] / layout_h if layout_h else 1.0
    return (box["x"] + left * scale_x, box["y"] + top * scale_y)


async def _widget_frame(frame: Frame, page: Page, watched: set[Frame], deadline: float) -> bool:
    """Whether a frame that could not be read matters: the page itself, one
    that held a check, or one whose address says it is a widget. A frame
    whose navigation has not committed yet has no URL of its own, so its
    ``<iframe>`` element's ``src`` is read instead, within ``deadline``."""
    if frame is page.main_frame or frame in watched:
        return True
    url = frame.url
    if not url:
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        try:
            element = await asyncio.wait_for(frame.frame_element(), left)
            src = await asyncio.wait_for(
                element.get_attribute("src"), max(0.0, deadline - time.monotonic())
            )
            url = src or ""
        except (PlaywrightError, TimeoutError):
            url = ""
    return _WIDGET_URL.search(url) is not None


async def _cancel_and_wait[T](tasks: list[asyncio.Task[T]]) -> None:
    """Cancel the tasks that are still running and wait until they have
    ended, so no read outlives the call that started it. A finished task
    is left as it is."""
    running = [task for task in tasks if not task.done()]
    for task in running:
        task.cancel()
    if running:
        await asyncio.wait(running)


async def _probe_within(
    frame: Frame, deadline: float
) -> tuple[dict[str, object], tuple[float, float] | None] | None:
    """The frame's probe result and offset, or ``None`` when it could not be
    read by ``deadline``."""
    try:
        raw, offset = await asyncio.wait_for(_probe_frame(frame), deadline - time.monotonic())
    except (PlaywrightError, TimeoutError):
        return None
    if not isinstance(raw, dict):
        return None
    return (cast(dict[str, object], raw), offset)


async def _probe_frame(frame: Frame) -> tuple[object, tuple[float, float] | None]:
    raw: object = await frame.evaluate(PROBE_SCRIPT)
    return (raw, await frame_offset(frame))


async def _read_frame(
    frame: Frame, page: Page, watched: set[Frame], deadline: float
) -> tuple[tuple[Check, ...], dict[str, float] | None, bool]:
    """One frame's checks, its viewport when it is the main frame, and
    whether it could not be read though it matters. The whole read,
    probe and offset together, ends by ``deadline``."""
    # Whether an unreadable frame matters is settled alongside the probe,
    # not after it: a hanging probe spends the whole budget, and the
    # ``src`` read that names a not-yet-committed widget frame would have
    # no time left. Both end by ``deadline``.
    widget = asyncio.create_task(_widget_frame(frame, page, watched, deadline))
    try:
        result = await _probe_within(frame, deadline)
        if result is None:
            return ((), None, await widget)
    finally:
        await _cancel_and_wait([widget])
    probe, offset = result
    if offset is None:
        return ((), None, False)
    viewport: dict[str, float] | None = None
    if frame is page.main_frame:
        viewport = {
            "width": _as_float(probe.get("vw")) or 1280.0,
            "height": _as_float(probe.get("vh")) or 800.0,
        }
    findings = probe.get("findings")
    items: list[object] = cast(list[object], findings) if isinstance(findings, list) else []
    checks = tuple(
        check
        for item in items
        if (check := check_from_finding(item, *offset, frame=frame)) is not None
    )
    return (checks, viewport, False)


async def find_checks(page: Page, watched: set[Frame], deadline: float | None) -> Reading:
    """The checks in front of the page now, and the page's viewport in CSS
    pixels. ``watched`` holds the frames that showed a check earlier in the
    same call: a frame in it that cannot be read makes the reading
    ``unreadable`` as the main frame does.

    Every frame is read at once under one total budget: ``deadline`` when
    the caller has one, capped at ``_PROBE_TIMEOUT_S`` from now; ``None``
    for that cap alone. However many frames hang, the read ends by that
    budget instead of spending it once per frame."""
    until = time.monotonic() + _PROBE_TIMEOUT_S
    if deadline is not None:
        until = min(until, deadline)
    frames = list(page.frames)
    tasks = [asyncio.create_task(_read_frame(frame, page, watched, until)) for frame in frames]
    try:
        results = await asyncio.gather(*tasks)
    finally:
        # gather leaves the other reads running when one raises.
        await _cancel_and_wait(tasks)
    readings: list[Check] = []
    viewport: dict[str, float] = {"width": 1280.0, "height": 800.0}
    unreadable = False
    for frame, (checks, frame_viewport, frame_unreadable) in zip(frames, results, strict=True):
        readings.extend(checks)
        if checks:
            watched.add(frame)
        if frame_viewport is not None:
            viewport = frame_viewport
        unreadable = unreadable or frame_unreadable
    return Reading(viewport, tuple(readings), unreadable)


async def poll_checks(page: Page, until: float, watched: set[Frame]) -> Reading:
    """Read the page again every ``_POLL_S`` until it says the check passed
    or ended, or ``until`` comes. A read that could not see a frame that
    matters is read again, never taken for an end."""
    reading: Reading = await find_checks(page, watched, until + READ_GRACE_S)
    while True:
        if checks_passed(reading.checks):
            return reading
        if reading_settled(reading):
            # A widget that is gone for a blink is a frame being rebuilt, not a check that passed.
            await asyncio.sleep(min(_GONE_SETTLED_S, max(0.0, until - time.monotonic())))
            reading = await find_checks(page, watched, until + READ_GRACE_S)
            if checks_passed(reading.checks) or reading_settled(reading):
                return reading
            continue
        left: float = until - time.monotonic()
        if left <= 0:
            return reading
        await asyncio.sleep(min(_POLL_S, left))
        reading = await find_checks(page, watched, until + READ_GRACE_S)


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
