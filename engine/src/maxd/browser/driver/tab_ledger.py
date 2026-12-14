"""The session's side of the tab ledger (task 559): record, and close left tabs.

The ledger file itself is ``maxd.browser.driver.ledger`` (ported from Dot).
This adapter knows the session's pages: it records the target ids of the
tabs this process has open whenever they change, and on start closes the
tabs a process that did not end cleanly left behind, and no others.
Failures are logged and the browser work goes on: a ledger that cannot be
written only means a crash would leave its tabs behind.
"""

import asyncio
import logging
from collections.abc import Sequence
from pathlib import Path

from playwright.async_api import BrowserContext, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import ledger
from maxd.browser.driver.read import close_left_targets, target_id

_LOG = logging.getLogger(__name__)


class TabLedger:
    """Records this process's open tabs; closes a dead process's left tabs."""

    def __init__(self, data_dir: Path) -> None:
        self._path = ledger.ledger_path(data_dir)
        self._target_ids: dict[int, tuple[Page, str]] = {}

    async def close_left(self, context: BrowserContext) -> None:
        """Close the tabs a Max process that did not end cleanly left.

        Only the tabs the ledger names for a dead process, and only while
        this Chrome still has them under the same id; every other tab is
        left alone. The entry is taken before closing, so a failed close
        never retries against the owner's tabs later.
        """
        try:
            left = await asyncio.to_thread(ledger.take_left, self._path)
        except OSError as error:
            _LOG.warning("browser_ledger_unreadable", extra={"error": str(error)})
            return
        if not left or context.browser is None:
            return
        try:
            closed = await close_left_targets(context.browser, left)
        except PlaywrightError as error:
            _LOG.warning("browser_left_tabs_not_closed", extra={"error": str(error)})
            return
        _LOG.info("browser_left_tabs_closed", extra={"named": len(left), "closed": closed})

    async def sync(
        self, context: BrowserContext | None, pages: Sequence[Page], startup: Page | None
    ) -> None:
        """Record the tabs this process has open now, and no other."""
        if context is None:
            return
        pages = list(pages)
        if startup is not None and all(page is not startup for page in pages):
            pages.append(startup)
        targets: set[str] = set()
        for page in pages:
            if page.is_closed():
                continue
            known = self._target_ids.get(id(page))
            if known is not None and known[0] is page:
                targets.add(known[1])
                continue
            try:
                found = await target_id(context, page)
            except PlaywrightError as error:
                _LOG.warning("browser_tab_not_recorded", extra={"error": str(error)})
                continue
            self._target_ids[id(page)] = (page, found)
            targets.add(found)
        self._target_ids = {
            key: value for key, value in self._target_ids.items() if not value[0].is_closed()
        }
        await self._record(frozenset(targets))

    async def forget(self) -> None:
        """A clean end leaves no entry, so the next process closes nothing."""
        self._target_ids = {}
        await self._record(frozenset())

    async def _record(self, targets: frozenset[str]) -> None:
        try:
            await asyncio.to_thread(ledger.record, self._path, targets)
        except OSError as error:
            _LOG.warning("browser_ledger_not_written", extra={"error": str(error)})
