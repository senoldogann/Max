"""Render a drawing the model wrote (SVG, or HTML with a canvas) to PNG (task 331).

The page is built here, purely, and shown in a browser started for this
one drawing and closed after it: the same Playwright Chromium (or Chrome
channel) the engine drives, but never Max's profile, so no cookie, login or
tab of the owner's is in reach. The page is isolated four times over:

- the context is offline and every request it makes is aborted, so nothing
  loads from the network or from this Mac;
- a content-security policy is the first thing in the document, so the page
  may load nothing but ``data:`` images and fonts and inline style (and, for
  HTML, inline script);
- the document is ``about:blank``, an origin that may not read ``file:``;
- WebRTC may not use a direct connection, and every proxied one goes to a
  port nothing listens on.

An SVG is shown as an ``<img>`` of a ``data:`` address, which Chromium draws
in its secure image mode: no script, no external resource, no interaction.
"""

import asyncio
import base64
import re
from dataclasses import dataclass
from typing import Literal, cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Route, async_playwright

from maxd.live.browser_cdp import cdp_call

type DrawingKind = Literal["svg", "html"]

#: What a drawn page may load: only what is written into it.
DRAWING_CSP_SVG = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
DRAWING_CSP_HTML = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data: blob:; font-src data:; base-uri 'none'; form-action 'none'"
)
#: The whole render, browser start included.
RENDER_TIMEOUT_SECONDS = 20.0
#: One step of the page (loading it, the screenshot), in milliseconds.
_STEP_TIMEOUT_MS = 8_000
_DOCTYPE = re.compile(r"^\s*<!doctype[^>]*>", re.IGNORECASE)
_SVG_OPEN = re.compile(r"<svg\b[^>]*>", re.IGNORECASE)
#: Chromium switches for the drawing browser: no direct WebRTC, a dead proxy.
_ARGS = (
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--webrtc-ip-handling-policy=disable_non_proxied_udp",
)
_DEAD_PROXY = "http://127.0.0.1:9"
_DRAWN_SVG = (
    "() => { const i = document.images[0]; return !!i && i.complete && i.naturalWidth > 0; }"
)
_TWO_FRAMES = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"


#: The longest edge of the copy the model sees; the owner gets the full PNG.
PREVIEW_EDGE = 1568
#: The JPEG quality of the model's copy, as the browser's screenshots use.
_PREVIEW_QUALITY = 80


class DrawingError(Exception):
    """The drawing could not be rendered; the text is the model's answer."""


@dataclass(frozen=True, slots=True)
class Drawing:
    """One drawing: what kind, its code, and the size of the picture in pixels."""

    kind: DrawingKind
    code: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class Rendered:
    """A drawing as the full PNG the reply carries and the JPEG copy the model sees."""

    png: bytes
    preview: bytes


def preview_scale(width: int, height: int) -> float:
    """How much the model's copy shrinks the picture: its long side at most PREVIEW_EDGE."""
    return min(1.0, PREVIEW_EDGE / max(width, height))


def _with_namespace(svg: str) -> str:
    """``svg`` with the SVG namespace on its root, which an ``<img>`` needs to draw it."""
    found = _SVG_OPEN.search(svg)
    if found is None or "xmlns=" in found.group(0):
        return svg
    opening = found.group(0)
    named = opening[:4] + ' xmlns="http://www.w3.org/2000/svg"' + opening[4:]
    return svg[: found.start()] + named + svg[found.end() :]


def svg_document(drawing: Drawing) -> str:
    """The page that shows an SVG as an image, filling the picture."""
    if _SVG_OPEN.search(drawing.code) is None:
        raise DrawingError("That is not SVG: it has no <svg> element.")
    data = base64.b64encode(_with_namespace(drawing.code).encode("utf-8")).decode("ascii")
    return (
        "<!doctype html>"
        f'<meta http-equiv="Content-Security-Policy" content="{DRAWING_CSP_SVG}">'
        '<meta charset="utf-8">'
        "<style>html,body{margin:0;padding:0;background:#fff;overflow:hidden}"
        "img{display:block;width:100vw;height:100vh;object-fit:contain}</style>"
        f'<img alt="" src="data:image/svg+xml;base64,{data}">'
    )


def html_document(drawing: Drawing) -> str:
    """The model's HTML with the drawing policy first, before anything it could run."""
    body = _DOCTYPE.sub("", drawing.code, count=1)
    return (
        "<!doctype html>"
        f'<meta http-equiv="Content-Security-Policy" content="{DRAWING_CSP_HTML}">'
        '<meta charset="utf-8">' + body
    )


def drawing_document(drawing: Drawing) -> str:
    """The isolated page for ``drawing``."""
    return svg_document(drawing) if drawing.kind == "svg" else html_document(drawing)


async def _abort(route: Route) -> None:
    await route.abort()


async def _settle(page: Page, drawing: Drawing) -> None:
    if drawing.kind == "svg":
        if not await page.evaluate(_DRAWN_SVG):
            raise DrawingError("The SVG did not draw. Check that it is valid, complete SVG.")
        return
    await page.evaluate(_TWO_FRAMES)


async def _preview(page: Page, drawing: Drawing) -> bytes:
    """A JPEG of the page, its long side at most PREVIEW_EDGE (review-526-r1).

    The full PNG can be 2048 px and 5 MiB, past what a provider takes as one
    image, so the model sees this smaller copy, shot from the same page.
    """
    cdp = await page.context.new_cdp_session(page)
    try:
        shot = await cdp_call(
            cdp,
            "Page.captureScreenshot",
            {
                "format": "jpeg",
                "quality": _PREVIEW_QUALITY,
                "clip": {
                    "x": 0,
                    "y": 0,
                    "width": drawing.width,
                    "height": drawing.height,
                    "scale": preview_scale(drawing.width, drawing.height),
                },
            },
            timeout_s=RENDER_TIMEOUT_SECONDS,
        )
    finally:
        await cdp.detach()
    data = cast(dict[str, object], shot).get("data") if isinstance(shot, dict) else None
    if not isinstance(data, str):
        raise DrawingError("The drawing browser could not draw that.")
    return base64.b64decode(data)


class DrawingRenderer:
    """Renders one drawing at a time in a browser started for it."""

    def __init__(self, channel: str | None) -> None:
        self._channel = channel
        self._lock = asyncio.Lock()

    async def render(self, drawing: Drawing) -> Rendered:
        """The drawing as PNG and as the model's copy.

        Raises :class:`DrawingError` when it cannot be drawn.
        """
        document = drawing_document(drawing)
        async with self._lock:
            try:
                async with asyncio.timeout(RENDER_TIMEOUT_SECONDS):
                    return await self._shoot(document, drawing)
            except TimeoutError as error:
                raise DrawingError("Drawing took too long and was stopped.") from error
            except PlaywrightError as error:
                raise DrawingError("The drawing browser could not draw that.") from error

    async def _shoot(self, document: str, drawing: Drawing) -> Rendered:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(
                channel=self._channel,
                headless=True,
                chromium_sandbox=self._channel is not None,
                args=list(_ARGS),
                proxy={"server": _DEAD_PROXY, "bypass": ""},
            )
            try:
                context = await browser.new_context(
                    viewport={"width": drawing.width, "height": drawing.height},
                    device_scale_factor=1,
                    offline=True,
                    accept_downloads=False,
                    service_workers="block",
                    java_script_enabled=True,
                )
                await context.route("**/*", _abort)
                page = await context.new_page()
                await page.set_content(document, wait_until="load", timeout=_STEP_TIMEOUT_MS)
                await _settle(page, drawing)
                png = await page.screenshot(
                    type="png", animations="disabled", timeout=_STEP_TIMEOUT_MS
                )
                return Rendered(png, await _preview(page, drawing))
            finally:
                await browser.close()
