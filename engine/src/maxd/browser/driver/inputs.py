"""The file input an upload fills: its frame, its handle, the fill (task 327).

Split out of ``driver/files.py`` in round 7 so the bounded fill and
its two failure shapes fit the size limit. ``RunFiles`` delegates
here; the chooser registry and downloads stay there.
"""

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field

from playwright.async_api import ElementHandle, FileChooser, FilePayload, Frame, Page
from playwright.async_api import Error as PlaywrightError

from maxd.action_identity import TARGET_CHANGED
from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.types import (
    ApprovalTargetChangedError,
    BrowserClosedError,
    BrowserDriverError,
    ElementRef,
    StaleRefError,
    TargetNotActionableError,
    UploadRefusal,
    UploadRefusedError,
    UploadUnconfirmedError,
)
from maxd.browser.failures import closed_hint, is_closed, log_browser_failure

#: One bounded read of a file input (rounds 8 and 9): its
#: ``multiple``, or ``"folder"`` for a ``webkitdirectory`` input, or
#: ``"detached"`` for one no longer in the document, or ``null`` for
#: anything that is not a file input. Playwright refuses a buffer
#: upload to a folder input before setting anything, and a detached
#: input must not be filled at all; neither may read as unconfirmed.
#: The facts are read in the page's main world, so a page that
#: overrides the getters can lie about them (round 9, accepted). A
#: lie that makes the input look unusable (one file only, a folder,
#: detached) only refuses. The other way round: a one-file input
#: that claims ``multiple`` and is given several files, or a folder
#: input that hides ``webkitdirectory``, gets past the card, and
#: Playwright then raises before setting anything, which reads as
#: unconfirmed. Two lies end in a success the page's visible input
#: never sees: a detached input that claims to be connected is
#: filled, and an input of another type that claims ``type``
#: ``file`` has nothing set while Playwright reports no error. None
#: of these gives a page a file the owner did not approve for it.
_FILE_INPUT_CHECK = (
    "(node) => !(node instanceof HTMLInputElement) || node.type !== 'file' ? null"
    " : !node.isConnected ? 'detached'"
    " : node.webkitdirectory ? 'folder' : node.multiple"
)
_UNCONFIRMED = (
    "The browser did not confirm the upload; the page may already have the "
    "files. Look at the page before trying again."
)


@dataclass(frozen=True, slots=True)
class InputFrame:
    """The frame holding a file input, by its URL (task 327).

    The URL comes from Playwright's frame, never from page script: a
    page can overwrite ``window.origin`` and put a site it does not have
    on the card (round 4). The tool computes the origin from this URL
    in Python and refuses a non-http/https/file frame, so a cross-origin
    iframe names itself and about:blank has no site to show. On the ref
    path ``handle`` is the one element handle from capture to upload
    (round 5): the recheck reads its frame and the upload fills it, so
    a ref re-resolved after an iframe navigates can never name the new
    document's look-alike input. The chooser path holds no handle; its
    own element is that handle.
    """

    url: str
    handle: ElementHandle | None = field(default=None, repr=False, compare=False)


def _closed(reason: str) -> BrowserClosedError:
    """The closed result, with its hint, instead of target-changed (round 7)."""
    return BrowserClosedError(
        f"The browser could not give the page the files: {reason}.{closed_hint(reason)}"
    )


class FileInputs:
    """Capture, check and fill one file input, every wait bounded."""

    def __init__(self, timeout_ms: int) -> None:
        self._timeout_ms = timeout_ms

    @property
    def _timeout_s(self) -> float:
        return self._timeout_ms / 1000

    async def input_frame(self, page: Page, ref: str, issued: ElementRef) -> InputFrame:
        """The frame holding the element ``ref`` names, with its handle (task 327).

        Playwright's own frame for the element, so a file input inside a
        cross-origin iframe reports the iframe, not the top page, and no
        page script decides the site the card shows (round 4). The handle
        travels with the frame: it is the element the recheck reads and
        the upload fills, never a ref resolved again after the gate
        (round 5). The caller disposes it when the call ends.
        """
        try:
            locator = await resolve_ref(page, ref, {ref: issued}, self._timeout_ms)
            handle = await locator.element_handle(timeout=self._timeout_ms)
        except StaleRefError:
            raise
        except (PlaywrightError, TimeoutError) as error:
            # A browser that closed during capture is the closed
            # result with its hint, not "could not be read" (round 8).
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            raise BrowserDriverError(f"ref {ref} could not be read; look again") from error
        try:
            frame = await handle.owner_frame()
        except (PlaywrightError, TimeoutError) as error:
            await self.dispose_handle(handle)
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            raise BrowserDriverError(f"ref {ref} has no page URL; look again") from error
        if frame is None:
            await self.dispose_handle(handle)
            raise BrowserDriverError(f"ref {ref} has no page URL; look again")
        return InputFrame(frame.url, handle)

    async def handle_frame_url(self, handle: ElementHandle) -> str:
        """The URL of ``handle``'s frame now; a gone document is target-changed (round 5)."""
        try:
            frame = await asyncio.wait_for(handle.owner_frame(), self._timeout_s)
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            raise ApprovalTargetChangedError(TARGET_CHANGED) from error
        if frame is None:
            raise ApprovalTargetChangedError(TARGET_CHANGED)
        return frame.url

    async def check_file_input(self, handle: ElementHandle, ref: str | None) -> bool:
        """Refuse unless ``handle`` is still a file input; return its ``multiple``.

        Run at capture on both paths (so several files to a one-file
        input and a folder input are refused before the approval
        card, rounds 8 and 9) and again in the recheck, before the
        live refusal: evaluate has no timeout, so a busy frame could
        hold it past a take-over and the fill would still deliver.
        Bounded like ``handle_frame_url``. ``ref`` is ``None`` on the
        chooser path, whose element is checked live in the recheck
        too: Playwright raises "Non-multiple file input can only
        accept single file", "Node is not an HTMLInputElement" and
        "[webkitdirectory] input requires passing a path to a
        directory" before anything is set, and those errors must not
        read as "the page may already have the files". An input
        re-rendered while the card waited is detached: its handle
        still evaluates as a file input, so ``isConnected`` is read
        in the same evaluate and a detached input is target-changed
        (round 9).
        """
        try:
            checked = await asyncio.wait_for(handle.evaluate(_FILE_INPUT_CHECK), self._timeout_s)
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            raise ApprovalTargetChangedError(TARGET_CHANGED) from error
        if checked == "detached":
            raise ApprovalTargetChangedError(TARGET_CHANGED)
        if checked == "folder":
            raise TargetNotActionableError(
                "this input takes a folder; Max uploads files only. "
                "Choose an input that takes files, then call browser_upload again"
            )
        if not isinstance(checked, bool):
            if ref is None:
                raise TargetNotActionableError(
                    "the file chooser's input is not a file input any more; open it again"
                )
            raise TargetNotActionableError(
                f"ref {ref} is not a file input; click it with browser_act to open its file "
                "chooser, then call browser_upload without a ref"
            )
        return checked

    async def dispose_handle(self, handle: ElementHandle) -> None:
        """Release an element handle; a page already gone is not an error."""
        with suppress(PlaywrightError):
            await handle.dispose()

    async def chooser_frame(self, chooser: FileChooser) -> InputFrame:
        """The frame holding the input that opened ``chooser`` (task 327).

        A cross-origin iframe's input opens the same page-level chooser as
        the top page's, and the iframe receives the file, so the frame is
        Playwright's for the chooser's element, never page script (round 4).
        """
        try:
            frame = await asyncio.wait_for(chooser.element.owner_frame(), self._timeout_s)
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            raise BrowserDriverError("the file chooser's frame is gone; open it again") from error
        if frame is None:
            raise BrowserDriverError("the file chooser's frame is gone; open it again")
        return InputFrame(frame.url)

    async def fill_file_input(
        self, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Give ``files`` straight to the captured file input; no chooser opens.

        The handle is the one capture took and the recheck read and
        checked (round 5): no ref is resolved after the gate. The two
        steps are bounded separately (round 7): Playwright's
        ``set_input_files`` first awaits ``owner_frame()`` with no
        timeout, so a frame that turns busy after the last refusal
        check held the fill past a take-over and still delivered.
        ``owner_frame`` is awaited here under ``wait_for`` first; a
        failure or timeout there is target-changed and nothing was
        sent. The live ``refusal`` is read again between the steps
        (round 8): a frame busy for less than the bound answered
        inside it, and a take-over during that wait still delivered.
        The fill itself is then bounded whole; a failure or timeout
        from that step is unconfirmed, because ``setInputFiles`` may
        already have set the files and only its ``change`` dispatch
        is still running. The rule that is really met: after the last
        refusal check a file can still land within one bounded step
        (the fill's own inner frame wait is page-holdable too). A
        take-over during that step puts its note on the result. A
        Stop cancels the call (the file may still land). A policy
        change to Block in that window is not reported. Buffers,
        never paths.
        """
        if await self._owner_frame(handle) is None:
            raise ApprovalTargetChangedError(TARGET_CHANGED)
        if denied := refusal():
            raise UploadRefusedError(denied)
        try:
            await asyncio.wait_for(
                handle.set_input_files(files, timeout=self._timeout_ms), self._timeout_s
            )
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            raise UploadUnconfirmedError(_UNCONFIRMED) from error

    async def answer_chooser(
        self, chooser: FileChooser, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        """Give ``files`` to ``chooser``; the same two bounded steps as the fill.

        ``chooser.set_files`` has the fill's shape (round 7): an
        unbounded ``owner_frame`` wait inside, then the timed step
        whose failure may mean the page already has the files. The
        live ``refusal`` is read again between the steps (round 8),
        under the same rule as the fill: after that last check a
        file can still land within one bounded step. A take-over
        during that step puts its note on the result. A Stop cancels
        the call (the file may still land). A policy change to Block
        in that window is not reported. Buffers, never paths: the
        tool read them after the gate, so what the page gets is what
        was checked.
        """
        if await self._owner_frame(chooser.element) is None:
            raise BrowserDriverError("the file chooser is gone; open it again")
        if denied := refusal():
            raise UploadRefusedError(denied)
        try:
            await asyncio.wait_for(
                chooser.set_files(files, timeout=self._timeout_ms), self._timeout_s
            )
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            raise UploadUnconfirmedError(_UNCONFIRMED) from error

    async def _owner_frame(self, handle: ElementHandle) -> Frame | None:
        """Bounded ``owner_frame``; failing here means no bytes can have left.

        ``None`` is the caller's target-changed (fill) or chooser-gone
        (chooser) result; a closed browser raises its own result.
        """
        try:
            return await asyncio.wait_for(handle.owner_frame(), self._timeout_s)
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise _closed(reason) from error
            return None
