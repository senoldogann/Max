"""Pure: which server address belongs to a tab's current document (review 523 r2).

A main-frame navigation response only says where a document *would* come
from: a 204 or a download never commits, and the tab keeps its old
document. So a response's address is held as pending under the response's
URL, and becomes the tab's address only when the browser reports that the
main frame committed a new document at that URL. A new document with no
matching response (a back/forward cache restore, a page Max did not hear
load) clears the address: unknown counts as the owner's network. A move
within the document (``pushState``, a fragment) keeps it, because the
server cannot change without a new document.

Two sources report a main-frame move, in no fixed order: Playwright, which
also updates ``page.url``, and the tab's own DevTools session, the only one
that says whether the move made a new document. Between the first and the
second the tab is unsettled and its address unknown, so ``page.url`` never
pairs with the previous document's server. Playwright's report reaches
Python first, so a reader that wakes on it waits for the tab to settle
(``settling``) rather than reading an ordinary page as unknown.
"""

from collections.abc import Hashable

#: Pending responses kept per tab; a page cannot grow the table without bound.
_MAX_PENDING = 16


def document_url(url: str) -> str:
    """The URL without its fragment: a response never carries one."""
    return url.split("#", 1)[0]


class ServedAddresses[K: Hashable, V]:
    """Per tab: responses not yet committed, the committed document's lookup, and moves
    Playwright reported that the DevTools session has not explained yet."""

    def __init__(self) -> None:
        self._pending: dict[K, dict[str, V]] = {}
        self._committed: dict[K, tuple[str, V]] = {}
        self._main_frame: dict[K, str] = {}
        self._unsettled: set[K] = set()

    def responded(self, tab: K, url: str, lookup: V) -> None:
        """A main-frame navigation response for ``url``; it counts only once committed."""
        pending = self._pending.setdefault(tab, {})
        key = document_url(url)
        pending.pop(key, None)
        pending[key] = lookup
        while len(pending) > _MAX_PENDING:
            del pending[next(iter(pending))]

    def moved(self, tab: K, url: str) -> None:
        """Playwright saw the main frame move to ``url``; new document or not is unknown."""
        key = document_url(url)
        current = self._committed.get(tab)
        if current is None or current[0] != key or key in self._pending.get(tab, {}):
            self._unsettled.add(tab)

    def committed(self, tab: K, frame_id: str, url: str) -> None:
        """The main frame committed a new document at ``url``; other pending responses
        never will."""
        self._main_frame[tab] = frame_id
        self._unsettled.discard(tab)
        pending = self._pending.pop(tab, {})
        key = document_url(url)
        if key in pending:
            self._committed[tab] = (key, pending[key])
        else:
            self._committed.pop(tab, None)

    def within(self, tab: K, frame_id: str, url: str) -> None:
        """A frame moved within its document; the main frame keeps its server."""
        if self._main_frame.get(tab) != frame_id:
            return
        self._unsettled.discard(tab)
        current = self._committed.get(tab)
        if current is not None:
            self._committed[tab] = (document_url(url), current[1])

    def settling(self, tab: K) -> bool:
        """Whether the tab is unsettled with an address the commit may still give it."""
        return tab in self._unsettled and (tab in self._committed or bool(self._pending.get(tab)))

    def lookup(self, tab: K) -> V | None:
        """The current document's lookup, or None when its server is unknown."""
        if tab in self._unsettled:
            return None
        current = self._committed.get(tab)
        return current[1] if current is not None else None

    def forget(self, tab: K) -> None:
        self._pending.pop(tab, None)
        self._committed.pop(tab, None)
        self._main_frame.pop(tab, None)
        self._unsettled.discard(tab)
