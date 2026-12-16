"""The console lines and background calls each of a run's tabs keeps.

A small adapter over three Playwright page events (``console``, ``pageerror``,
``response``): every tab a run owns is watched when it is recorded, so a page
that logs or fetches before the run reads it is still readable. Nothing is
read from the page here; the tab's own events do the work, so a console or
network read costs no round trip to the page.

Pure bookkeeping otherwise: the same object is unit-tested with plain fakes.
"""

from collections import deque

from playwright.async_api import Page

from maxd.browser.watch.console import (
    KEPT_MESSAGES,
    ConsoleEntry,
    note_message,
    note_page_error,
)
from maxd.browser.watch.network import KEPT_CALLS, Fetched, note_response


class TabWatch:
    """What each run's tabs wrote to the console and asked their servers for."""

    def __init__(self) -> None:
        self._console: dict[str, deque[ConsoleEntry]] = {}
        self._calls: dict[str, deque[Fetched]] = {}
        #: Tabs still watched per run; a closed tab's late events are
        #: rejected instead of landing in the run's records.
        self._watching: dict[str, set[Page]] = {}

    def watch(self, run_id: str, page: Page) -> None:
        """Keep ``page``'s console lines, uncaught errors and background calls."""
        console = self._console.setdefault(run_id, deque(maxlen=KEPT_MESSAGES))
        calls = self._calls.setdefault(run_id, deque(maxlen=KEPT_CALLS))
        self._watching.setdefault(run_id, set()).add(page)

        def watched() -> bool:
            return page in self._watching.get(run_id, ())

        page.on("console", lambda message: note_message(console, message) if watched() else None)
        page.on("pageerror", lambda error: note_page_error(console, error) if watched() else None)
        page.on("response", lambda response: note_response(calls, response) if watched() else None)

    def console(self, run_id: str) -> tuple[ConsoleEntry, ...]:
        """The run's kept console lines and uncaught errors, oldest first."""
        return tuple(self._console.get(run_id, ()))

    def calls(self, run_id: str) -> tuple[Fetched, ...]:
        """The run's kept XHR and fetch calls, oldest first."""
        return tuple(self._calls.get(run_id, ()))

    def call(self, run_id: str, number: int) -> Fetched | None:
        """The kept call a number names, or ``None`` when it is no longer kept."""
        for kept in self._calls.get(run_id, ()):
            if kept.number == number:
                return kept
        return None

    def forget_page(self, run_id: str, page: Page) -> None:
        """One tab is gone: its late events no longer reach the run."""
        watching = self._watching.get(run_id)
        if watching is not None:
            watching.discard(page)

    def forget(self, run_id: str) -> None:
        """Drop everything a finished run's tabs wrote."""
        self._console.pop(run_id, None)
        self._calls.pop(run_id, None)
        self._watching.pop(run_id, None)

    def clear(self) -> None:
        """Drop every run's records, for a browser that closed."""
        self._console.clear()
        self._calls.clear()
        self._watching.clear()
