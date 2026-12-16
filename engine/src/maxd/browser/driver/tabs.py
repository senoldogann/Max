"""The tab half of a Chrome session: which page a run owns, and how it is kept.

Moved out of ``session.py`` without changing a line of behaviour (task 562),
so that module keeps room for the tab reads the open pull requests add.
``ChromeSession`` inherits these methods; nothing else calls them.
"""

import asyncio

from playwright.async_api import BrowserContext, CDPSession, Page

from maxd.browser.driver.cursor import PageCursor
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.page_events import (
    PageEvents,
    background_notice,
    fell_back_notice,
    too_many_tabs_notice,
)
from maxd.browser.driver.pages import RunPages
from maxd.browser.driver.read import close_pages, open_background_page
from maxd.browser.driver.tab_ledger import TabLedger
from maxd.browser.driver.types import BrowserConfig, BrowserDriverError, ElementRef
from maxd.browser.watch import TabWatch
from maxd.teardown import start_or_cleanup

#: The most tabs one run keeps open at once, its first tab and popups included.
MAX_RUN_TABS = 8


class TabBookkeeping:
    """One tab per run: opened on the first action, adopted from a popup, closed at the end.

    The state these methods read is built by ``ChromeSession.__init__``; the
    annotations below name it so both modules type-check.
    """

    _config: BrowserConfig
    _lock: asyncio.Lock
    _context: BrowserContext | None
    _startup_page: Page | None
    _crashed: list[Page]
    _pages: RunPages[Page]
    _events: PageEvents
    _records: TabWatch
    _files: RunFiles
    _cursor: PageCursor
    _issued_refs: dict[str, dict[str, ElementRef]]
    _ledger: TabLedger

    def _browser_up(self) -> bool:
        context = self._context
        if context is None:
            return False
        browser = context.browser
        return browser is not None and browser.is_connected()

    def _connected(self, page: Page) -> bool:
        if self._is_dead(page):
            return False
        browser = page.context.browser
        return browser is not None and browser.is_connected()

    def _is_dead(self, page: Page) -> bool:
        return page.is_closed() or any(page is item for item in self._crashed)

    def _mark_crashed(self, page: Page) -> None:
        # A crash report for a tab already forgotten is a late
        # callback: it must not leave a reference behind (task 724).
        if page is not self._startup_page and all(
            page is not item for item in self._pages.all_pages()
        ):
            return
        if all(page is not item for item in self._crashed):
            self._crashed.append(page)

    def _on_popup(self, run_id: str, opener: Page, popup: Page) -> None:
        """A run's tab opened another: adopt it when the run's action did it.

        A run that already holds ``MAX_RUN_TABS`` tabs gets no more: the new
        one is closed and the run is told (review-523-r1).
        """
        if not self._pages.owns(run_id, opener):
            self._events.close_unowned(popup)
            return
        if len(self._pages.tabs(run_id)) >= MAX_RUN_TABS:
            self._events.close_unowned(popup)
            self._events.claim_expected(run_id)
            self._events.note(run_id, too_many_tabs_notice(popup.url, MAX_RUN_TABS))
            return
        popup.on("crash", self._mark_crashed)
        self._watch(run_id, popup)
        self._events.track_opens_later(run_id, popup)
        self._files.track_later(run_id, popup)
        if self._pages.get(run_id) is opener and self._events.claim_expected(run_id):
            self._pages.adopt(run_id, popup)
            self._issued_refs.pop(run_id, None)
            self._events.adopted(run_id, popup)
            return
        self._pages.keep(run_id, popup)
        self._events.note(run_id, background_notice(popup.url))

    async def close_page(self, run_id: str) -> None:
        """Close the run's own tab, if it still has one."""
        async with self._lock:
            await self._close_page(run_id)

    async def _forget_page(self, run_id: str, page: Page) -> None:
        """Clear every page-scoped record of one tab (task 724, finding 3).

        The caller has already dropped the page from ``RunPages``, so
        late callbacks see a tab the run no longer owns and are
        rejected; this removes what they would have recreated."""
        self._crashed = [item for item in self._crashed if item is not page]
        await self._events.forget_page(run_id, page)
        self._records.forget_page(run_id, page)
        await self._files.forget_page(run_id, page)
        await self._cursor.forget(page)

    async def _close_page(self, run_id: str) -> None:
        pages = self._pages.close(run_id)
        self._issued_refs.pop(run_id, None)
        await self._events.forget(run_id, pages)
        self._records.forget(run_id)
        await self._files.forget(run_id)
        for page in pages:
            self._crashed = [item for item in self._crashed if item is not page]
            await self._cursor.forget(page)
        await close_pages(pages)
        await self._ledger.sync(self._context, self._pages.all_pages(), self._startup_page)

    def _current(self, run_id: str) -> Page | None:
        """The run's current live tab; when an adopted tab closed, the one under it."""
        page = self._pages.get(run_id)
        if page is not None and self._connected(page):
            return page
        back = self._pages.fall_back(run_id)
        if back is None or not self._connected(back):
            return None
        self._issued_refs.pop(run_id, None)
        self._events.note(run_id, fell_back_notice(back.url))
        return back

    def _watch(self, run_id: str, page: Page) -> None:
        self._events.watch(run_id, page)
        self._records.watch(run_id, page)
        self._files.watch(run_id, page)
        # Max's pointer on this tab, from its first document (task 608).
        self._cursor.track_later(page)

    async def _open_page(self) -> Page:
        startup, self._startup_page = self._startup_page, None
        if startup is not None and not self._is_dead(startup):
            return startup
        context = self._context
        assert context is not None
        return await open_background_page(context, self._config.action_timeout_ms)

    async def new_teach_page(self) -> tuple[Page, CDPSession]:
        """Open an owner lesson tab without giving any run a page reference to it."""
        async with self._lock:
            context = self._context
            if context is None or not self._browser_up():
                raise BrowserDriverError("the lesson browser is no longer available")
            page = await start_or_cleanup(context.new_page(), lambda opened: close_pages((opened,)))
            try:
                return page, await context.new_cdp_session(page)
            except BaseException:
                await close_pages((page,))
                raise

    def _require_page(self, run_id: str) -> Page:
        """The run's own live page, never another run's and never a new one."""
        page = self._current(run_id)
        if page is None:
            raise BrowserDriverError("the browser page is closed or has not started")
        return page
