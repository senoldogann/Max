"""A run's screenshots: viewport, masked, element and saving (task 843).

Split out of ``files`` so each module stays under the line limit; the
methods are ``RunFiles``' own, mixed in. The host provides
``_timeout_ms`` and ``run_dir``.
"""

import re
from collections.abc import Awaitable, Callable
from contextlib import suppress
from pathlib import Path
from typing import cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Locator, Page

from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.files_logic import clip_to_viewport
from maxd.browser.driver.types import BrowserDriverError, ElementRef
from maxd.browser.labels import REMOVE_OVERLAY_SCRIPT, RefMark, overlay_script
from maxd.json_types import JsonObject

type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]


class RunScreenshots:
    """The screenshot half of ``RunFiles`` (see ``files``)."""

    _timeout_ms: int

    def run_dir(self, run_id: str) -> Path:
        raise NotImplementedError

    async def screenshot(self, page: Page, marks: tuple[RefMark, ...] = ()) -> bytes:
        """A PNG of the page's viewport, carrying the snapshot's ref marks (task 559).

        The badges are a page overlay drawn for the shot and removed right
        after, on every path, so the page the owner sees is left as it was.
        """
        if not marks:
            return await page.screenshot(type="png", timeout=self._timeout_ms)
        await page.evaluate(overlay_script(marks))
        try:
            return await page.screenshot(type="png", timeout=self._timeout_ms)
        finally:
            with suppress(PlaywrightError):
                await page.evaluate(REMOVE_OVERLAY_SCRIPT)

    async def screenshot_masked(self, page: Page, mask: list[Locator]) -> bytes:
        """A PNG of the page's viewport with the secret fields covered.

        ``mask`` covers the secret fields (task 310): a masked shot
        never shows a filled value, even one the page rendered. The
        mask is required, never optional: an unmasked shot of a run
        with a registered secret is a different call, not a default.
        """
        return await page.screenshot(type="png", timeout=self._timeout_ms, mask=mask)

    async def element_screenshot(self, page: Page, ref: str, issued: ElementRef) -> bytes:
        """A PNG of one element of the latest view, clipped to the viewport (task 327).

        A tall element is shot as its visible part only.
        """
        locator = await resolve_ref(page, ref, {ref: issued}, self._timeout_ms)
        await locator.scroll_into_view_if_needed(timeout=self._timeout_ms)
        box = await locator.bounding_box(timeout=self._timeout_ms)
        if box is None:
            raise BrowserDriverError(f"ref {ref} has no box on the page; look again")
        width, height = await self._viewport(page)
        clipped = clip_to_viewport(
            (box["x"], box["y"], box["width"], box["height"]), float(width), float(height)
        )
        if clipped is None:
            raise BrowserDriverError(f"ref {ref} is outside the viewport; look again")
        x, y, clip_width, clip_height = clipped
        return await page.screenshot(
            type="png",
            timeout=self._timeout_ms,
            clip={"x": x, "y": y, "width": clip_width, "height": clip_height},
        )

    async def _viewport(self, page: Page) -> tuple[float, float]:
        """The tab's viewport in CSS pixels, from CDP (task 327).

        ``window.innerWidth`` is the page's own world and a page can
        redefine it; the layout metrics cannot be talked into a size.
        """
        cdp = await page.context.new_cdp_session(page)
        try:
            metrics = await cast(_Send, cdp.send)("Page.getLayoutMetrics", {})
        finally:
            with suppress(PlaywrightError):
                await cdp.detach()
        viewport = metrics.get("cssLayoutViewport")
        if not isinstance(viewport, dict):
            raise BrowserDriverError("the browser did not report the tab's size; look again")
        width, height = viewport.get("clientWidth"), viewport.get("clientHeight")
        if not isinstance(width, int | float) or not isinstance(height, int | float):
            raise BrowserDriverError("the browser did not report the tab's size; look again")
        return float(width), float(height)

    def save_screenshot(self, run_id: str, png: bytes) -> Path:
        """Write a PNG into the run's screenshots folder under a fresh number.

        The number follows the highest one already there, never the
        count, so deleting an earlier screenshot cannot make this save
        land on a later one (task 746). The file is created
        exclusively and a collision moves to the next number, so a
        screenshot another save just took is never overwritten; a
        failed write removes its partial file and propagates.
        """
        folder = self.run_dir(run_id) / "screenshots"
        folder.mkdir(parents=True, exist_ok=True)
        taken = [
            int(match.group(1))
            for path in folder.glob("screenshot-*.png")
            if (match := re.fullmatch(r"screenshot-(\d+)\.png", path.name)) is not None
        ]
        number = max(taken, default=0) + 1
        while True:
            path = folder / f"screenshot-{number}.png"
            try:
                with path.open("xb") as file:
                    file.write(png)
            except FileExistsError:
                number += 1
                continue
            except OSError:
                with suppress(OSError):
                    path.unlink()
                raise
            return path
