"""The tab half of a Chrome session: which page a run owns, and how it is kept.

Moved out of ``session.py`` without changing a line of behaviour (task 562),
so that module keeps room for the tab reads the open pull requests add.
``ChromeSession`` inherits these methods; nothing else calls them.
"""

import asyncio

from playwright.async_api import BrowserContext, CDPSession, Page

from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.page_events import PageEvents, background_notice, fell_back_notice
from maxd.browser.driver.pages import RunPages
from maxd.browser.driver.read import close_pages, open_background_page
from maxd.browser.driver.tab_ledger import TabLedger
from maxd.browser.driver.types import BrowserConfig, BrowserDriverError, ElementRef
from maxd.browser.modes import MODE_OWN
from maxd.browser.watch import TabWatch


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
        self._crashed.append(page)

    def _on_popup(self, run_id: str, opener: Page, popup: Page) -> None:
        """A run's tab opened another: adopt it when the run's action did it."""
        if not self._pages.owns(run_id, opener):
            self._events.close_unowned(popup)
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

    async def _close_page(self, run_id: str) -> None:
        pages = self._pages.close(run_id)
        self._issued_refs.pop(run_id, None)
        self._events.forget(run_id, pages)
        self._records.forget(run_id)
        self._files.forget(run_id)
        await close_pages(pages)
        await self._sync_ledger()

    async def _sync_ledger(self) -> None:
        """Record this process's open tabs, in Max's own Chrome only.

        The ledger file is shared by both modes' sessions; recording the
        owner's Chrome would overwrite the own-mode record and could name
        the owner's tabs for a later close (tasks 554, 559).
        """
        if self._config.mode == MODE_OWN:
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
            page = await context.new_page()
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

    def page_of(self, run_id: str) -> Page | None:
        """The run's page, for callers that may look but not act."""
        return self._pages.get(run_id)

    def live_page(self, run_id: str | None) -> Page | None:
        """The run's current tab for the live view (``None``: the newest run); never opens one."""
        target = run_id if run_id is not None else self.active_run()
        if target is None:
            return None
        return self._current(target)

    def active_run(self) -> str | None:
        """The run whose page the live view follows by default."""
        for run_id in reversed(self._pages.runs()):
            page = self._pages.get(run_id)
            if page is not None and self._connected(page):
                return run_id
        return None
