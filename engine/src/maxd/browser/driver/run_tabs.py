"""A run's navigation in its own tabs: history, viewport, waiting for text, more tabs (task 615).

``ChromeSession`` inherits these methods. Every one reaches only the
calling run's own pages through ``RunPages``: a tab number names a tab of
that run, never another run's. A tab the run opens here is created in the
background like its first tab, so the owner's tab and window stay in front.
The waits run outside the session lock, so a long wait never holds the live
view or another run's tools.
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.action_identity import TARGET_CHANGED
from maxd.browser.driver.read import close_pages
from maxd.browser.driver.settle import SETTLE_MAX_MS, SETTLE_QUIET_MS, wait_dom_quiet
from maxd.browser.driver.tabs import MAX_RUN_TABS, TabBookkeeping
from maxd.browser.driver.types import (
    ApprovalTargetChangedError,
    BrowserDriverError,
    NavigationTimeoutError,
)
from maxd.json_types import JsonObject
from maxd.vault.redaction import keep_head

__all__ = ["MAX_RUN_TABS", "RunTab", "RunTabs", "history_target", "history_urls"]

#: How much of a tab's title is kept raw; the shown cut comes after the run's
#: redaction, in ``render_tabs`` (task 639).
_KEPT_TITLE_CHARS = 8000

type _Send = Callable[[str], Awaitable[JsonObject]]


@dataclass(frozen=True, slots=True)
class RunTab:
    """One of a run's tabs: its number, address, title and server, and whether it is current."""

    number: int
    url: str
    title: str
    served_from: str | None
    current: bool


async def history_urls(page: Page) -> tuple[tuple[str, ...], int]:
    """The tab's history entries' addresses and the index of the current one."""
    cdp = await page.context.new_cdp_session(page)
    try:
        answer = await cast(_Send, cdp.send)("Page.getNavigationHistory")
    finally:
        await cdp.detach()
    entries = answer.get("entries")
    index = answer.get("currentIndex")
    if not isinstance(entries, list) or not isinstance(index, int):
        raise BrowserDriverError("the browser did not describe the tab's history")
    urls: list[str] = []
    for entry in entries:
        url = entry.get("url") if isinstance(entry, dict) else None
        if not isinstance(url, str):
            raise BrowserDriverError("the browser did not describe the tab's history")
        urls.append(url)
    return tuple(urls), index


def history_target(urls: tuple[str, ...], index: int, step: int) -> str | None:
    """The address ``step`` entries away from the current one, or ``None`` when there is none."""
    target = index + step
    return urls[target] if 0 <= target < len(urls) else None


def _retrieve(future: "asyncio.Future[None]") -> None:
    """Mark an abandoned wait's own failure as seen; the caller already answered."""
    if not future.cancelled():
        future.exception()


class RunTabs(TabBookkeeping):
    """History, viewport, text waits and several tabs, each on the calling run's own pages."""

    async def _page_for(self, run_id: str) -> Page:
        """The run's page, opened on its first action; ``ChromeSession`` defines it."""
        raise NotImplementedError

    async def history_entry(self, run_id: str, step: int) -> str | None:
        """The address going back (-1) or forward (1) would open in the run's tab."""
        async with self._lock:
            page = self._require_page(run_id)
            urls, index = await history_urls(page)
        return history_target(urls, index, step)

    async def go_history(self, run_id: str, step: int, expected: str) -> None:
        """Go back or forward one entry, only to the address the gate judged."""
        async with self._lock:
            page = self._require_page(run_id)
            urls, index = await history_urls(page)
            if history_target(urls, index, step) != expected:
                raise ApprovalTargetChangedError(TARGET_CHANGED)
            go = page.go_back if step < 0 else page.go_forward
            try:
                await go(wait_until="domcontentloaded", timeout=self._config.navigation_timeout_ms)
            except PlaywrightTimeoutError as error:
                raise NavigationTimeoutError(
                    f"going to {expected} did not finish within "
                    f"{self._config.navigation_timeout_ms} ms"
                ) from error
            except PlaywrightError as error:
                raise BrowserDriverError(f"going to {expected} failed: {error}") from error
            self._issued_refs[run_id] = {}
            await wait_dom_quiet(
                page, SETTLE_QUIET_MS, SETTLE_MAX_MS, self._config.action_timeout_ms
            )

    async def set_viewport(self, run_id: str, width: int, height: int) -> None:
        """Size the viewport of the run's current tab, in CSS pixels."""
        async with self._lock:
            page = self._require_page(run_id)
            await page.set_viewport_size({"width": width, "height": height})
            self._issued_refs[run_id] = {}

    async def wait_text(
        self, run_id: str, text: str, timeout_s: float, leaves: Callable[[str, str | None], bool]
    ) -> bool:
        """Whether ``text`` showed on the run's current tab within ``timeout_s``.

        Visible text only, any case; the wait follows the tab across
        navigations and holds no session lock. It ends at once, as not
        shown, when the tab reaches a page ``leaves`` names (its address and
        server), so how long it took says nothing about a page Max withholds
        (review-523-r1).
        """
        async with self._lock:
            page = self._require_page(run_id)
        moved = asyncio.Event()

        def navigated(frame: Frame) -> None:
            if frame is page.main_frame:
                moved.set()

        found = page.get_by_text(text).filter(visible=True).first
        waiting = asyncio.ensure_future(found.wait_for(state="attached", timeout=timeout_s * 1000))
        page.on("framenavigated", navigated)
        try:
            return await self._wait_unless_left(page, waiting, moved, leaves)
        except PlaywrightTimeoutError:
            return False
        except PlaywrightError as error:
            if page.is_closed():
                raise BrowserDriverError("the tab closed while Max waited") from error
            raise BrowserDriverError(f"the wait failed: {error}") from error
        finally:
            page.remove_listener("framenavigated", navigated)
            waiting.cancel()
            waiting.add_done_callback(_retrieve)

    async def _wait_unless_left(
        self,
        page: Page,
        waiting: "asyncio.Future[None]",
        moved: asyncio.Event,
        leaves: Callable[[str, str | None], bool],
    ) -> bool:
        while True:
            moved.clear()
            # The server first: it waits for a move to settle, then the URL is current.
            served = await self._events.served_from(page)
            if leaves(page.url, served):
                return False
            if waiting.done():
                waiting.result()
                return True
            watcher = asyncio.ensure_future(moved.wait())
            try:
                await asyncio.wait((waiting, watcher), return_when=asyncio.FIRST_COMPLETED)
            finally:
                watcher.cancel()

    async def tabs(self, run_id: str) -> tuple[RunTab, ...]:
        """The run's open tabs, oldest first; never another run's."""
        async with self._lock:
            current = self._current(run_id)
            listed: list[RunTab] = []
            for number, page in self._pages.tabs(run_id):
                if not self._connected(page):
                    continue
                listed.append(
                    RunTab(
                        number,
                        page.url,
                        await self._title(page),
                        await self._events.served_from(page),
                        page is current,
                    )
                )
            return tuple(listed)

    async def _title(self, page: Page) -> str:
        try:
            title = await asyncio.wait_for(page.title(), self._config.action_timeout_ms / 1000)
        except (PlaywrightError, TimeoutError):
            return ""
        return keep_head(title, _KEPT_TITLE_CHARS)

    def _tab(self, run_id: str, number: int) -> Page:
        for listed, page in self._pages.tabs(run_id):
            if listed == number and self._connected(page):
                return page
        raise BrowserDriverError(f"this run has no tab {number}; list its tabs")

    async def tab_address(self, run_id: str, number: int) -> tuple[str, str | None]:
        """The address of one of the run's tabs and the server it came from."""
        async with self._lock:
            page = self._tab(run_id, number)
        return page.url, await self._events.served_from(page)

    async def switch_tab(self, run_id: str, number: int, expected: str) -> None:
        """Make one of the run's tabs current while it still shows ``expected``.

        It stays in the background: Chrome's front tab is the owner's.
        """
        async with self._lock:
            page = self._tab(run_id, number)
            if page.url != expected or not self._pages.select(run_id, page):
                raise ApprovalTargetChangedError(TARGET_CHANGED)
            self._issued_refs.pop(run_id, None)

    async def close_tab(self, run_id: str, number: int, expected: str) -> None:
        """Close one of the run's tabs while it still shows ``expected``."""
        async with self._lock:
            page = self._tab(run_id, number)
            if page.url != expected:
                raise ApprovalTargetChangedError(TARGET_CHANGED)
            current = self._pages.get(run_id)
            self._pages.drop(run_id, page)
            if page is current:
                self._issued_refs.pop(run_id, None)
            # Every page-scoped record goes with the tab, not only at
            # run end (task 724, finding 3).
            await self._forget_page(run_id, page)
            await close_pages((page,))
            await self._ledger.sync(self._context, self._pages.all_pages(), self._startup_page)

    async def open_tab(self, run_id: str) -> int:
        """Open a blank tab in the background and make it the run's current tab.

        A run without a tab gets its first one. Returns the new tab's number.
        """
        async with self._lock:
            if self._current(run_id) is None:
                page = await self._page_for(run_id)
                return self._number_of(run_id, page)
            if len(self._pages.tabs(run_id)) >= MAX_RUN_TABS:
                raise BrowserDriverError(
                    f"this run already has {MAX_RUN_TABS} tabs open; close one first"
                )
            page = await self._open_page()
            self._pages.adopt(run_id, page)
            self._issued_refs.pop(run_id, None)
            page.on("crash", self._mark_crashed)
            self._watch(run_id, page)
            await self._events.track_opens(run_id, page)
            await self._files.track(run_id, page)
            await self._ledger.sync(self._context, self._pages.all_pages(), self._startup_page)
            return self._number_of(run_id, page)

    def _number_of(self, run_id: str, page: Page) -> int:
        return next(number for number, item in self._pages.tabs(run_id) if item is page)
