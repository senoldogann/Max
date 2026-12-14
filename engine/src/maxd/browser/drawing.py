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
from typing import Literal

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page, Route, async_playwright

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


class DrawingError(Exception):
    """The drawing could not be rendered; the text is the model's answer."""


@dataclass(frozen=True, slots=True)
class Drawing:
    """One drawing: what kind, its code, and the size of the picture in pixels."""

    kind: DrawingKind
    code: str
    width: int
    height: int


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


class DrawingRenderer:
    """Renders one drawing at a time in a browser started for it."""

    def __init__(self, channel: str | None) -> None:
        self._channel = channel
        self._lock = asyncio.Lock()

    async def render(self, drawing: Drawing) -> bytes:
        """The drawing as PNG bytes; raises :class:`DrawingError` when it cannot be drawn."""
        document = drawing_document(drawing)
        async with self._lock:
            try:
                async with asyncio.timeout(RENDER_TIMEOUT_SECONDS):
                    return await self._shoot(document, drawing)
            except TimeoutError as error:
                raise DrawingError("Drawing took too long and was stopped.") from error
            except PlaywrightError as error:
                raise DrawingError("The drawing browser could not draw that.") from error

    async def _shoot(self, document: str, drawing: Drawing) -> bytes:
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
                return await page.screenshot(
                    type="png", animations="disabled", timeout=_STEP_TIMEOUT_MS
                )
            finally:
                await browser.close()
