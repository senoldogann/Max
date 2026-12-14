"""Open a run's tab, read a page into a raw snapshot, close pages: thin Playwright adapters.

A run's tab opens in the background (task 327): Chrome creates it behind the
tab the owner is on, so a run starting never brings Chrome to the front or
takes the owner's tab away. Playwright has no background open, so the tab is
created over CDP and picked up when Playwright attaches to it, by target id.
When no Chrome window exists at all, creating the target opens one; there
are no tab groups, and tabs are tracked per run (see ``RunPages``). If the
attach times out, or any step fails, the created target is closed again, so
no tab is left behind unrecorded.
"""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import TypedDict, cast

from playwright.async_api import Browser, BrowserContext, Frame, Page
from playwright.async_api import Error as PlaywrightError

from maxd.action_identity import TARGET_CHANGED
from maxd.browser.driver.page_events import PageEvents
from maxd.browser.driver.types import ApprovalTargetChangedError, BrowserDriverError, RawSnapshot
from maxd.json_types import JsonObject
from maxd.local_network import is_local_address, is_local_url

type _Send = Callable[[str, JsonObject], Awaitable[JsonObject]]

_LOG = logging.getLogger(__name__)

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


async def target_id(context: BrowserContext, page: Page) -> str:
    """The id Chrome gave this tab; a restarted Chrome gives it to no tab again."""
    session = await context.new_cdp_session(page)
    try:
        info = await cast(_Send, session.send)("Target.getTargetInfo", {})
    finally:
        await session.detach()
    target = info["targetInfo"]
    if not isinstance(target, dict) or not isinstance(target.get("targetId"), str):
        raise BrowserDriverError("the browser did not describe the run's tab")
    return cast(str, target["targetId"])


async def _close_target(browser: Browser, target_id: str) -> None:
    """Close a target created for a run whose attach failed; it is not the run's tab."""
    session = await browser.new_browser_cdp_session()
    try:
        await cast(_Send, session.send)("Target.closeTarget", {"targetId": target_id})
    except PlaywrightError as error:
        # The browser may already have dropped it; nothing is left to close.
        _LOG.warning("browser_background_target_close_failed", extra={"error": str(error)})
    finally:
        await session.detach()


async def open_background_page(context: BrowserContext, timeout_ms: int) -> Page:
    """A new tab behind the current one, once Playwright has attached to it.

    Every error path closes the target created above, so a timed-out open
    leaves no tab behind.
    """
    browser = context.browser
    if browser is None:
        raise BrowserDriverError("the browser is not connected")
    opened: asyncio.Queue[Page] = asyncio.Queue()
    listener = opened.put_nowait
    context.on("page", listener)
    created_id: str | None = None
    opened_page: Page | None = None
    try:
        session = await browser.new_browser_cdp_session()
        try:
            created = await cast(_Send, session.send)(
                "Target.createTarget", {"url": "about:blank", "background": True}
            )
        finally:
            await session.detach()
        target = created.get("targetId")
        if not isinstance(target, str):
            raise BrowserDriverError("the browser did not describe the run's tab")
        created_id = target
        async with asyncio.timeout(timeout_ms / 1000):
            while opened_page is None:
                page = await opened.get()
                if await target_id(context, page) == created_id:
                    opened_page = page
    except TimeoutError as error:
        raise BrowserDriverError("the browser did not open the run's tab") from error
    finally:
        context.remove_listener("page", listener)
        if opened_page is None and created_id is not None:
            await _close_target(browser, created_id)
    if opened_page is None:
        raise BrowserDriverError("the browser did not open the run's tab")
    return opened_page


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


async def close_left_targets(browser: Browser, left: frozenset[str]) -> int:
    """Close the page targets ``left`` names that this Chrome still has (task 559).

    Only those: a tab the ledger does not name is never touched. Returns
    how many were closed.
    """
    if not left:
        return 0
    closed = 0
    session = await browser.new_browser_cdp_session()
    try:
        answer = await cast(_Send, session.send)("Target.getTargets", {})
        infos = answer.get("targetInfos")
        for info in infos if isinstance(infos, list) else []:
            if not isinstance(info, dict):
                continue
            target = info.get("targetId")
            if isinstance(target, str) and target in left and info.get("type") == "page":
                await cast(_Send, session.send)("Target.closeTarget", {"targetId": target})
                closed += 1
    finally:
        with contextlib.suppress(PlaywrightError):
            await session.detach()
    return closed


MOVED_TO_LOCAL = (
    "error [local_network]: the page moved to an address on your local network, and Max "
    "did not read it; use browser_look to read it (Max checks the owner's permissions first)"
)


@dataclass(frozen=True, slots=True)
class ApprovedRead:
    url: str
    local: bool

    def verify(self, url: str, server: str | None) -> None:
        if not self.local and (
            is_local_url(url) or (server is not None and is_local_address(server))
        ):
            raise ApprovalTargetChangedError(MOVED_TO_LOCAL)
        if url != self.url:
            raise ApprovalTargetChangedError(TARGET_CHANGED)


@contextlib.asynccontextmanager
async def guard_read(
    page: Page, events: PageEvents, approved: ApprovedRead
) -> AsyncGenerator[None]:
    """Reject even a navigation away and back while the read awaits Chrome."""
    moved = False

    def navigated(frame: Frame) -> None:
        nonlocal moved
        if frame is page.main_frame:
            moved = True

    async def verify() -> None:
        server = await events.served_from(page)
        approved.verify(page.url, server)
        if moved:
            raise ApprovalTargetChangedError(TARGET_CHANGED)

    page.on("framenavigated", navigated)
    try:
        await verify()
        yield
        await verify()
    finally:
        page.remove_listener("framenavigated", navigated)
