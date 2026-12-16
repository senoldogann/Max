"""What a run's tabs did on their own: dialogs, new tabs, and where a page came from.

An adapter over Playwright page events (task 203). Dialogs are answered at
once, because an open dialog blocks the page: dismissed, unless the run's
current step is a commit the gate passed, which may accept a ``confirm()``.
Every dialog, and every tab a page opened, becomes a notice the model reads
in its next view. The address each tab's document was served from is kept
(see ``served``), so a public name that resolved to a local address is still
seen as local.

Playwright reports a new tab only once it has committed its first page,
which can be after the step that opened it has settled. Chrome's
``Page.windowOpen`` fires before the click returns, so a window opened
during a run's act is expected: the act waits for it and adopts it.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import cast

from playwright.async_api import CDPSession, Dialog, Page, Response
from playwright.async_api import Error as PlaywrightError

from maxd.browser.cdp import cdp_on
from maxd.browser.driver.pages import RunPages
from maxd.browser.driver.served import ServedAddresses
from maxd.browser.driver.shutdown import DRIVER_STOP_TIMEOUT_SECONDS, bounded_step
from maxd.browser.driver.types import BrowserDriverError
from maxd.json_types import JsonObject
from maxd.vault.redaction import clip, keep_head

_LOG = logging.getLogger(__name__)

#: A page's own text in a notice is cut to this many characters, once redacted.
_NOTICE_TEXT_CHARS = 300
#: How much of a dialog's message is kept raw until the run's next view.
_KEPT_MESSAGE_CHARS = 8000
#: Notices kept per run until its next view; older ones are dropped first.
_MAX_NOTICES = 8
#: How often an act checks whether the tab it opened has arrived.
_ARRIVAL_POLL_S = 0.01
#: How long a read waits for Chrome to say whether a move made a new document;
#: past it the page's server counts as unknown (review 523 r2).
_SETTLE_S = 2.0


@dataclass(frozen=True, slots=True)
class DialogNotice:
    """A dialog Max answered, its message kept raw until the run's next view.

    The message is cut only when the line is rendered, after the run's
    redaction, so a filled value in it is matched whole (task 639).
    """

    kind: str
    message: str
    accepted: bool

    def line(self, redact: Callable[[str], str]) -> str:
        """The line the model reads, with the message redacted before it is cut."""
        said = (
            f': "{clip(self.message, _NOTICE_TEXT_CHARS, redact)}"' if self.message.strip() else ""
        )
        answer = "accepted it" if self.accepted else "dismissed it"
        return f"The page showed a {self.kind} dialog{said}. Max {answer}."


#: What a run's tabs did on their own: a line, or a dialog rendered at view time.
Notice = str | DialogNotice


def dialog_notice(kind: str, message: str, accepted: bool) -> DialogNotice:
    """The notice of a dialog Max answered; its message is kept raw, bounded."""
    return DialogNotice(kind, keep_head(message, _KEPT_MESSAGE_CHARS), accepted)


def adopted_notice(url: str) -> str:
    return f"A new tab opened: {url}. Max now works in that tab."


def background_notice(url: str) -> str:
    return (
        f"The page opened another tab by itself: {url}. Max stayed on this tab; "
        "use browser_navigate to open that address if you need it."
    )


def too_many_tabs_notice(url: str, limit: int) -> str:
    return (
        f"The page opened another tab: {url}. Max closed it, because this run already "
        f"has {limit} tabs open; close one with browser_tabs if you need that address."
    )


def fell_back_notice(url: str) -> str:
    return f"The tab Max was working in closed. Max is back on the previous tab: {url}."


async def _server_ip(response: Response) -> str | None:
    address = await response.server_addr()
    return address["ipAddress"] if address is not None else None


def _report_failure[T](task: "asyncio.Task[T]") -> None:
    """Retrieve a background lookup that failed (its page went away), so it is logged once."""
    if task.cancelled():
        return
    error = task.exception()
    if error is not None:
        _LOG.warning("browser_page_event_failed", extra={"error": str(error)})


class PageEvents:
    """Per-run dialog answers, notices, and served addresses."""

    def __init__(self, on_popup: Callable[[str, Page, Page], None], pages: RunPages[Page]) -> None:
        self._on_popup = on_popup
        self._pages = pages
        self._notices: dict[str, list[Notice]] = {}
        self._adopted: dict[str, list[Page]] = {}
        self._loading: dict[str, list[Page]] = {}
        self._confirming: dict[str, Page] = {}
        self._served: ServedAddresses[Page, asyncio.Task[str | None]] = ServedAddresses()
        #: Each tab's window-open CDP session, detached when the tab
        #: is forgotten so no session or frame state outlives it
        #: (task 724, finding 3).
        self._open_sessions: dict[Page, CDPSession] = {}
        # Runs inside an act, and the windows their act opened that have not arrived.
        self._acting: dict[str, Page] = {}
        self._expected: dict[str, int] = {}

    def watch(self, run_id: str, page: Page) -> None:
        """Answer dialogs, report new tabs and note served addresses on ``page``.

        Registered before any other ``framenavigated`` listener, so a listener
        that reads the served address after a move sees the tab unsettled.
        """
        page.on("dialog", lambda dialog: self._answer(run_id, page, dialog))
        page.on("popup", lambda popup: self._on_popup(run_id, page, popup))
        page.on(
            "response",
            lambda response: (
                self._note_response(page, response) if self._pages.owns(run_id, page) else None
            ),
        )
        page.on(
            "framenavigated",
            lambda frame: (
                self._served.moved(page, frame.url)
                if frame.parent_frame is None and self._pages.owns(run_id, page)
                else None
            ),
        )

    async def track_opens(self, run_id: str, page: Page) -> None:
        """Hear a tab ask for a new window, before the new tab exists, and hear which
        main-frame moves made a new document."""
        cdp = await page.context.new_cdp_session(page)
        # Playwright types CDP params and results as unknown; Page.enable takes none.
        send = cast(Callable[[str], Awaitable[JsonObject]], cdp.send)
        await send("Page.enable")
        if not self._pages.owns(run_id, page):
            # The tab closed while this attached: leave nothing behind.
            await bounded_step("tab_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)
            return
        previous = self._open_sessions.pop(page, None)
        if previous is not None:
            await bounded_step("tab_cdp_detach", previous.detach(), DRIVER_STOP_TIMEOUT_SECONDS)
        self._open_sessions[page] = cdp

        def opening(_event: JsonObject) -> None:
            if self._pages.owns(run_id, page):
                self._window_opening(run_id, page)

        def new_document(event: JsonObject) -> None:
            if self._pages.owns(run_id, page):
                self._new_document(page, event)

        def within(event: JsonObject) -> None:
            if self._pages.owns(run_id, page):
                self._within(page, event)

        cdp_on(cdp, "Page.windowOpen", opening)
        cdp_on(cdp, "Page.frameNavigated", new_document)
        cdp_on(cdp, "Page.navigatedWithinDocument", within)

    def track_opens_later(self, run_id: str, page: Page) -> None:
        """``track_opens`` from a synchronous event handler."""
        task = asyncio.ensure_future(self.track_opens(run_id, page))
        task.add_done_callback(_report_failure)

    @asynccontextmanager
    async def acting(self, run_id: str, timeout_s: float) -> AsyncGenerator[None]:
        """Only openings observed during the act can arrive during its final wait."""
        self.begin_act(run_id)
        try:
            yield
            self.end_act(run_id)
            await self.wait_expected(run_id, timeout_s)
        finally:
            self._acting.pop(run_id, None)
            self._expected.pop(run_id, None)

    def begin_act(self, run_id: str) -> None:
        if (page := self._pages.get(run_id)) is not None:
            self._acting[run_id] = page
        self._expected.pop(run_id, None)

    def end_act(self, run_id: str) -> None:
        self._acting.pop(run_id, None)

    def claim_expected(self, run_id: str) -> bool:
        """Whether a new tab is one the run's act opened; each opening is claimed once."""
        count = self._expected.get(run_id, 0)
        if count == 0:
            return False
        if count == 1:
            del self._expected[run_id]
        else:
            self._expected[run_id] = count - 1
        return True

    async def wait_expected(self, run_id: str, timeout_s: float) -> None:
        """Wait, at most ``timeout_s``, for the tabs the run's act opened to arrive."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        try:
            while self._expected.get(run_id, 0) > 0 and loop.time() < deadline:
                await asyncio.sleep(_ARRIVAL_POLL_S)
        finally:
            self._expected.pop(run_id, None)

    def allow_confirm(self, run_id: str, allowed: bool) -> None:
        """Whether a ``confirm()`` raised now belongs to a commit the gate passed."""
        if allowed and (page := self._acting.get(run_id)) is not None:
            self._confirming[run_id] = page
        else:
            self._confirming.pop(run_id, None)

    def note(self, run_id: str, text: Notice) -> None:
        notices = self._notices.setdefault(run_id, [])
        notices.append(text)
        del notices[:-_MAX_NOTICES]

    def adopted(self, run_id: str, page: Page) -> None:
        """A tab the run's action opened: wait for it once, announce it once."""
        self._adopted.setdefault(run_id, []).append(page)
        self._loading.setdefault(run_id, []).append(page)

    def loading(self, run_id: str) -> tuple[Page, ...]:
        """Adopted tabs not yet waited on, for the caller to wait on once."""
        return tuple(self._loading.pop(run_id, ()))

    def take(self, run_id: str) -> tuple[Notice, ...]:
        """The run's notices since its last view, oldest first, then forget them."""
        adopted: list[Notice] = [adopted_notice(page.url) for page in self._adopted.pop(run_id, [])]
        notices = self._notices.pop(run_id, [])
        return (*adopted, *notices)[-_MAX_NOTICES:]

    async def served_from(self, page: Page) -> str | None:
        """The IP address the page's current document was served from, if known.

        Right after a main-frame move, waits (at most ``_SETTLE_S``) for Chrome to say
        whether it made a new document; a caller reads ``page.url`` after this returns.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + _SETTLE_S
        while self._served.settling(page) and loop.time() < deadline:
            await asyncio.sleep(_ARRIVAL_POLL_S)
        lookup = self._served.lookup(page)
        if lookup is None:
            return None
        try:
            return await lookup
        except PlaywrightError as error:
            # Unknown is not public: the page is not read without it.
            raise BrowserDriverError(f"where the page came from is unknown: {error}") from error

    async def forget_page(self, run_id: str, page: Page) -> None:
        """One tab is gone: its frame state, its session, its place in
        the run's adopted/loading lists (task 724, finding 3). The
        run's notices and other tabs stay."""
        self._served.forget(page)
        for kept in (self._adopted.get(run_id), self._loading.get(run_id)):
            if kept is not None:
                kept[:] = [item for item in kept if item is not page]
        if self._confirming.get(run_id) is page:
            self._confirming.pop(run_id, None)
        if self._acting.get(run_id) is page:
            self._acting.pop(run_id, None)
        cdp = self._open_sessions.pop(page, None)
        if cdp is not None:
            await bounded_step("tab_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)

    async def forget(self, run_id: str, pages: tuple[Page, ...]) -> None:
        self._notices.pop(run_id, None)
        self._adopted.pop(run_id, None)
        self._loading.pop(run_id, None)
        self._confirming.pop(run_id, None)
        self._acting.pop(run_id, None)
        self._expected.pop(run_id, None)
        for page in pages:
            await self.forget_page(run_id, page)

    async def _answer(self, run_id: str, page: Page, dialog: Dialog) -> None:
        accept = dialog.type == "confirm" and self._confirming.get(run_id) is page
        if self._pages.owns(run_id, page):
            self.note(run_id, dialog_notice(dialog.type, dialog.message, accept))
        try:
            if accept:
                await dialog.accept()
            else:
                await dialog.dismiss()
        except PlaywrightError as error:
            # The page closed under the dialog; nothing is left to answer.
            _LOG.warning(
                "browser_dialog_unanswered", extra={"type": dialog.type, "error": str(error)}
            )

    def _window_opening(self, run_id: str, page: Page) -> None:
        if self._acting.get(run_id) is page and self._pages.get(run_id) is page:
            self._expected[run_id] = self._expected.get(run_id, 0) + 1

    def close_unowned(self, popup: Page) -> None:
        asyncio.create_task(popup.close()).add_done_callback(_report_failure)

    def _note_response(self, page: Page, response: Response) -> None:
        request = response.request
        # A service worker's fetch has no frame; only the top document counts.
        if request.service_worker is not None or not request.is_navigation_request():
            return
        if request.frame.parent_frame is not None:
            return
        lookup = asyncio.ensure_future(_server_ip(response))
        lookup.add_done_callback(_report_failure)
        self._served.responded(page, response.url, lookup)

    def _new_document(self, page: Page, event: JsonObject) -> None:
        frame = event.get("frame")
        # A child frame's document is not the tab's.
        if not isinstance(frame, dict) or "parentId" in frame:
            return
        frame_id, url = frame.get("id"), frame.get("url")
        if isinstance(frame_id, str) and isinstance(url, str):
            self._served.committed(page, frame_id, url)

    def _within(self, page: Page, event: JsonObject) -> None:
        frame_id, url = event.get("frameId"), event.get("url")
        if isinstance(frame_id, str) and isinstance(url, str):
            self._served.within(page, frame_id, url)
