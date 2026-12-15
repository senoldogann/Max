"""The navigation half of ``BrowserView``: history, links, viewport, text waits and tabs (task 615).

``BrowserView`` inherits these methods and defines the view state they use;
the stubs below name that state so both modules type-check. Every page read
here is the same untrusted, fenced view a look returns, and a page on the
owner's network that the gate never judged is withheld exactly as after an
act. The tab list names each of the run's own tabs by number; a tab on the
owner's network shows its address but not its title, because its title was
never read through the gate.
"""

import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from maxd.browser.driver import BrowserDriverError, ChromeSession
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.run_tabs import RunTab
from maxd.browser.driver.types import RawSnapshot
from maxd.browser.snapshot import fence_untrusted
from maxd.browser.view.errors import error_line
from maxd.browser.view.notices import withheld
from maxd.browser.view.render import PreviousView, redacted_snapshot, render_links
from maxd.local_network import is_engine_url, is_local_url, served_locally
from maxd.vault.redaction import clip

_URL_CHARS = 300
_TITLE_CHARS = 200


@dataclass(frozen=True, slots=True)
class ViewToken:
    """One view's validity: page generation and view sequence.
    Recorded before a gate or plan, compared after; reading it
    changes nothing."""

    generation: int
    seq: int


def _tab_is_local(tab: RunTab) -> bool:
    return served_locally(tab.url, tab.served_from)


def render_tabs(tabs: Sequence[RunTab], url: str, nonce: str, redact: Callable[[str], str]) -> str:
    """The run's tabs, one line each, fenced as page text: addresses and titles come from pages.

    ``redact`` (the run's filled values) runs on each address and title before
    it is flattened or cut: a GET login form leaves its password in the URL (task 639).
    """
    if not tabs:
        return "This run has no tab yet; browser_navigate opens one."
    lines = [f"# {len(tabs)} tabs of this run; switch or close one by its number"]
    for tab in tabs:
        local = _tab_is_local(tab)
        title = (
            "(title not read: local network)" if local else clip(tab.title, _TITLE_CHARS, redact)
        )
        address = clip(tab.url, _URL_CHARS, redact)
        mark = " (current)" if tab.current else ""
        lines.append(f"- tab {tab.number}{mark}: {title or '(no title)'} -> {address}")
    return fence_untrusted(url, "\n".join(lines), nonce)


class NavigationView:
    """History, links, viewport, text waits and tabs for one run's page."""

    _session: ChromeSession
    _run_id: str
    _previous: PreviousView | None
    _redact: Callable[[str], str]

    def token(self) -> ViewToken:
        raise NotImplementedError

    def _bump(self) -> None:
        raise NotImplementedError

    def _forget(self) -> None:
        raise NotImplementedError

    def _sync_refs(self) -> None:
        raise NotImplementedError

    def _notes(self, url: str) -> str:
        raise NotImplementedError

    async def _full_view(self, gate_saw_local: bool) -> str:
        raise NotImplementedError

    async def _approved_snapshot(
        self, approved: ApprovedRead, links: bool = False
    ) -> tuple[RawSnapshot, ViewToken]:
        raise NotImplementedError

    def _issue_found(self, snapshot: RawSnapshot, refs: Sequence[str], token: ViewToken) -> None:
        raise NotImplementedError

    def _render(
        self,
        snapshot: RawSnapshot,
        previous: PreviousView | None,
        gate_saw_local: bool,
        token: ViewToken,
    ) -> str:
        raise NotImplementedError

    async def look_approved(self, approved: ApprovedRead) -> str:
        raise NotImplementedError

    async def navigate(self, url: str) -> str:
        raise NotImplementedError

    async def history_entry(self, step: int) -> str | None:
        """Where going back (-1) or forward (1) leads; ``None`` without a tab or an entry."""
        try:
            return await self._session.history_entry(self._run_id, step)
        except BrowserDriverError:
            return None

    async def history(self, step: int, url: str) -> str:
        """Go back or forward to ``url``, the entry the gate judged, and read the page there."""
        self._bump()
        self._forget()
        try:
            await self._session.go_history(self._run_id, step, url)
            return await self._full_view(is_local_url(url))
        except BrowserDriverError as error:
            return error_line(error.code, str(error))

    async def links(self, limit: int, approved: ApprovedRead) -> str:
        """The whole page's web links; the refs shown become actable, the diff base stays."""
        snapshot, token = await self._approved_snapshot(approved, links=True)
        notes = self._notes(snapshot.url)
        found = render_links(
            redacted_snapshot(snapshot, self._redact), limit, secrets.token_hex(8), self._redact
        )
        self._issue_found(snapshot, found.refs, token)
        return notes + found.text

    async def resize(self, width: int, height: int, approved: ApprovedRead) -> str:
        """Size the tab's viewport, then the full view of the page at that size."""
        try:
            await self._session.set_viewport(self._run_id, width, height)
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        return f"# viewport set to {width}x{height}\n" + await self.look_approved(approved)

    async def wait_text(self, text: str, timeout_s: float, approved: ApprovedRead) -> str:
        """Wait for visible text, then the settled view of wherever the tab is.

        A page on the owner's network the gate did not judge is withheld,
        and then whether the text showed is not said either: the wait ends
        as soon as the tab reaches such a page, so its length says nothing.
        """
        self._sync_refs()
        self._bump()
        ports = self._session.engine_ports

        def leaves(url: str, served: str | None) -> bool:
            return is_engine_url(url, ports) or (not approved.local and served_locally(url, served))

        try:
            found = await self._session.wait_text(self._run_id, text, timeout_s, leaves)
            token = self.token()
            snapshot = await self._session.snapshot(self._run_id)
        except BrowserDriverError as error:
            self._forget()
            return error_line(error.code, str(error))
        self._sync_refs()
        refused = withheld(snapshot, approved.local, self._session.engine_ports)
        view = self._render(snapshot, self._previous, approved.local, token)
        if refused:
            return view
        status = "the text showed" if found else f"the text did not show within {timeout_s:g} s"
        return f"# {status}\n{view}"

    async def tab_list(self, approved: ApprovedRead) -> str:
        """The run's own tabs, fenced; titles of tabs on the owner's network are not read."""
        tabs = await self._session.tabs(self._run_id)
        return render_tabs(tabs, approved.url, secrets.token_hex(8), self._redact)

    async def tab_address(self, number: int) -> tuple[str, str | None] | None:
        """One of the run's tabs' address and server; ``None`` when there is no such tab."""
        try:
            return await self._session.tab_address(self._run_id, number)
        except BrowserDriverError:
            return None

    async def open_tab(self, url: str) -> str:
        """Open ``url`` in a new background tab that becomes the run's current tab.

        The note on the tab follows the page, so an error still leads the result.
        """
        try:
            number = await self._session.open_tab(self._run_id)
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        page = await self.navigate(url)
        return f"{page}\n# tab {number} opened; it is now the run's current tab"

    async def switch_tab(self, number: int, approved: ApprovedRead) -> str:
        """Make tab ``number`` current while it shows the approved page, then read it."""
        try:
            await self._session.switch_tab(self._run_id, number, approved.url)
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        page = await self.look_approved(approved)
        return f"{page}\n# tab {number} is now the run's current tab"

    async def close_tab(self, number: int, url: str) -> str:
        """Close tab ``number`` while it still shows ``url``."""
        try:
            await self._session.close_tab(self._run_id, number, url)
        except BrowserDriverError as error:
            return error_line(error.code, str(error))
        self._sync_refs()
        return f"Tab {number} closed. Look before acting on the run's current tab."
