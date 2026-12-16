"""The life cycle of a Chrome session: start, close, profile, browser CDP.

Moved out of ``session.py`` without changing behaviour (task 843, slice 2),
so that module stays under the 400-line limit. ``ChromeSession`` inherits
these methods; nothing else calls them. The state they read is built by
``ChromeSession.__init__``; the annotations below name what
``TabBookkeeping`` does not already name, so both modules type-check.
"""

import asyncio
import logging

from playwright.async_api import BrowserContext, CDPSession, Playwright

from maxd.browser.driver.extensions import ExtensionLoader
from maxd.browser.driver.launch import launch_context
from maxd.browser.driver.page_events import PageEvents
from maxd.browser.driver.shutdown import (
    DRIVER_STOP_TIMEOUT_SECONDS,
    bounded_step,
    close_context_and_driver,
)
from maxd.browser.driver.tabs import TabBookkeeping
from maxd.browser.driver.types import BrowserDriverError
from maxd.browser.profiles import ProfileError, empty_profile_folder, prepare_profile_folder
from maxd.teardown import finish_teardown, start_or_cleanup

_LOG = logging.getLogger(__name__)


class SessionLifecycle(TabBookkeeping):
    """Starting and closing Chrome on the profile, and the browser CDP session."""

    _playwright: Playwright | None
    _extensions: ExtensionLoader
    _browser_cdp: CDPSession | None

    async def start(self) -> None:
        """Start Chrome and its profile; pages wait for the first action."""
        async with self._lock:
            await self._ensure_context()

    async def _ensure_context(self) -> None:
        if self._context is not None and self._browser_up():
            return
        await self._close()
        # Empty Incognito and write the zoom before Chrome starts on
        # the profile in use (task 556).
        await asyncio.to_thread(self._prepare_profile)
        playwright, context = await launch_context(self._config)
        # Provisional ownership first, before any await (task 724,
        # finding 2): from here a cancellation or a startup failure
        # closes both handles instead of losing them, so a later
        # close() is never the only thing that could have.
        self._playwright = playwright
        self._context = context
        startup = next((page for page in context.pages if not page.is_closed()), None)
        self._startup_page = startup
        if startup is not None:
            startup.on("crash", self._mark_crashed)
        try:
            await self._ledger.close_left(context)
            # Approved extensions load again at each start; a failure is logged (task 560).
            try:
                await self._extensions.reload_at_start()
            except BrowserDriverError as error:
                _LOG.warning("browser_extensions_start_failed", extra={"error": str(error)})
        except BaseException:
            await self._close()
            raise

    async def close(self) -> bool:
        """Close Chrome; whether both handles are proven closed."""
        async with self._lock:
            return await self._close()

    async def _close(self) -> bool:
        context, playwright = self._context, self._playwright
        self._pages.clear()
        self._startup_page = None
        self._context = None
        self._playwright = None
        self._issued_refs = {}
        self._crashed = []
        cdp, self._browser_cdp = self._browser_cdp, None
        self._events = PageEvents(self._on_popup, self._pages)
        self._records.clear()
        # Every step finishes even if the caller is cancelled: the
        # references above are already gone, so nothing could retry
        # a skipped driver stop.
        return await finish_teardown(self._close_steps(context, playwright, cdp))

    async def _close_steps(
        self,
        context: BrowserContext | None,
        playwright: Playwright | None,
        cdp: CDPSession | None,
    ) -> bool:
        # A clean end leaves no ledger entry, and a failed forget
        # never skips the closes after it. The forget is a local
        # file write with no peer to wedge, so it keeps main's
        # unbounded wait; bounding it would abandon the write
        # mid-flight to race a later record.
        try:
            await self._ledger.forget()
        except Exception as error:
            _LOG.warning("browser_ledger_forget_failed", extra={"error": str(error)})
        await self._files.clear()
        await self._cursor.clear()
        closed = await close_context_and_driver(context, playwright, cdp)
        if context is not None and self._config.incognito:
            # Incognito keeps nothing: what that Chrome kept goes (task 556).
            await asyncio.to_thread(empty_profile_folder, self._config.profile_dir)
        return closed

    def _prepare_profile(self) -> None:
        """Empty Incognito and write the zoom before Chrome starts (task 556)."""
        try:
            prepare_profile_folder(
                self._config.profile_dir, self._config.zoom_percent, self._config.incognito
            )
        except ProfileError as error:
            raise BrowserDriverError(str(error)) from error

    async def _open_browser_cdp(self) -> CDPSession:
        """The browser CDP session for ``Extensions``, made once; never locks (start holds it)."""
        if self._browser_cdp is not None:
            return self._browser_cdp
        browser = self._context.browser if self._context is not None else None
        if browser is None:
            raise BrowserDriverError("the browser is closed or has not started")
        self._browser_cdp = await start_or_cleanup(
            browser.new_browser_cdp_session(),
            lambda cdp: bounded_step(
                "browser_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS
            ),
        )
        return self._browser_cdp
