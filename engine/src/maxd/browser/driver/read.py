"""Read one page into a raw snapshot, and close pages: thin Playwright adapters."""

import contextlib
from typing import TypedDict, cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from maxd.browser.driver.types import RawSnapshot

_VIEWPORT_SCRIPT = """() => ({
  width: window.innerWidth,
  height: window.innerHeight,
  scrollX: window.scrollX,
  scrollY: window.scrollY,
  title: document.title.slice(0, 400),
})"""


class _PageView(TypedDict):
    width: int
    height: int
    scrollX: int
    scrollY: int
    title: str


async def read_snapshot(page: Page, timeout_ms: int, served_from: str | None) -> RawSnapshot:
    """The raw AI aria snapshot, with viewport size, scroll offset and server address."""
    text = await page.aria_snapshot(mode="ai", boxes=True, timeout=timeout_ms)
    view = cast(_PageView, await page.evaluate(_VIEWPORT_SCRIPT))
    return RawSnapshot(
        text=text,
        url=page.url,
        title=view["title"],
        viewport_width=view["width"],
        viewport_height=view["height"],
        scroll_x=view["scrollX"],
        scroll_y=view["scrollY"],
        served_from=served_from,
    )


async def close_pages(pages: tuple[Page, ...]) -> None:
    """Close each page that is still open."""
    for page in pages:
        if not page.is_closed():
            # A crash or a lost browser may already have taken the page.
            with contextlib.suppress(PlaywrightError):
                await page.close()
