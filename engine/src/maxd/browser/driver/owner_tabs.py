"""The owner's own tabs are never answered by Max (task 554).

Attaching over CDP hands Playwright the owner's whole default context.
Playwright's dialog manager answers a dialog no page listener claims:
it dismisses ``alert``/``confirm``/``prompt`` and *accepts*
``beforeunload``, so an owner tab with unsaved work would lose it to a
connection Max opened for its own tabs. A listener that does nothing
claims the dialog without answering it, leaving it on screen for the
owner. Every page in the attached context gets one, the pages already
open and the ones created after attach alike; a run's own tab also has
the run's answering handler (``page_events``), which is the one that
answers there. The guard is installed as soon as the context exists,
before any run tab opens.
"""

from playwright.async_api import BrowserContext, Dialog, Page


def _leave_for_owner(dialog: Dialog) -> None:
    """Claim ``dialog`` without answering it: it stays the owner's to answer."""


class OwnerTabGuard:
    """A non-dismissing dialog handler on every page of the owner's Chrome."""

    def __init__(self, context: BrowserContext) -> None:
        self._guarded: set[int] = set()
        for page in context.pages:
            self._guard(page)
        context.on("page", self._guard)

    def _guard(self, page: Page) -> None:
        if id(page) in self._guarded:
            return
        self._guarded.add(id(page))
        page.on("dialog", _leave_for_owner)
