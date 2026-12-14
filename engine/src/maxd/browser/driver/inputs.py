"""The file input an upload fills: its frame, its handle, the fill (task 327).

Split out of ``driver/files.py`` in round 7 so the bounded fill and
its two failure shapes fit the size limit. ``RunFiles`` delegates
here; the chooser registry and downloads stay there.
"""

import asyncio
from contextlib import suppress
from dataclasses import dataclass, field
from typing import cast

from playwright.async_api import ElementHandle, FileChooser, FilePayload, Frame, Page
from playwright.async_api import Error as PlaywrightError

from maxd.action_identity import TARGET_CHANGED
from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.types import (
    ApprovalTargetChangedError,
    BrowserDriverError,
    ElementRef,
    StaleRefError,
    TargetNotActionableError,
    UploadRefusal,
)
from maxd.browser.driver.upload_record import UploadRecord, closed_upload_error
from maxd.browser.failures import is_closed, log_browser_failure

#: One bounded read of a file input: ``[multiple, isConnected]``,
#: ``"folder"`` for a ``webkitdirectory`` input (Playwright
#: refuses a buffer upload to one before setting anything; that
#: may not read as unconfirmed), or ``null`` for a non-file
#: input. A detached input by ref must not be filled; a
#: chooser's detached input takes the files. Read in the page's
#: main world, so overridden getters can lie (accepted):
#: unusable-looking only refuses; a one-file input claiming
#: ``multiple`` or a folder hiding ``webkitdirectory`` gets past
#: the card and Playwright raises before setting anything
#: (unconfirmed); a detached input claiming connected is filled;
#: another type claiming ``file`` sets nothing, no error. None
#: gives a page an unapproved file.
_FILE_INPUT_CHECK = (
    "(node) => !(node instanceof HTMLInputElement) || node.type !== 'file' ? null"
    " : node.webkitdirectory ? 'folder' : [node.multiple, node.isConnected]"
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


@dataclass(frozen=True, slots=True)
class FileInputCheck:
    """``multiple``, and whether the input is out of the document."""

    multiple: bool
    detached: bool


class FileInputs(UploadRecord):
    """Capture, check and fill one file input, every wait bounded."""

    def __init__(self, timeout_ms: int) -> None:
        self._timeout_ms = timeout_ms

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
                raise closed_upload_error(reason) from error
            raise BrowserDriverError(f"ref {ref} could not be read; look again") from error
        try:
            frame = await handle.owner_frame()
        except (PlaywrightError, TimeoutError) as error:
            await self.dispose_handle(handle)
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise closed_upload_error(reason) from error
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
                raise closed_upload_error(reason) from error
            raise ApprovalTargetChangedError(TARGET_CHANGED) from error
        if frame is None:
            raise ApprovalTargetChangedError(TARGET_CHANGED)
        return frame.url

    async def check_file_input(self, handle: ElementHandle, ref: str | None) -> FileInputCheck:
        """Refuse unless ``handle`` is still a file input; return the check.

        Run at capture on both paths (several files to a one-file
        input and a folder input are refused before the card) and
        again in the recheck, before the live refusal, bounded
        like ``handle_frame_url``: a busy frame must not hold the
        check past a take-over and still deliver. Playwright's
        errors for a non-multiple, non-input or folder element
        raise before anything is set and must not read as "the
        page may already have the files". ``isConnected`` is read
        in the same evaluate: a detached input by ref (``ref`` is
        not ``None``) is refused saying why; a chooser's detached
        input is reported, not refused. The caller tells a
        chooser input that left the page after capture from one
        already out of it then.
        """
        try:
            checked: object = await asyncio.wait_for(
                handle.evaluate(_FILE_INPUT_CHECK), self._timeout_s
            )
        except (PlaywrightError, TimeoutError) as error:
            reason = log_browser_failure("browser_upload", error)
            if is_closed(reason):
                raise closed_upload_error(reason) from error
            raise ApprovalTargetChangedError(TARGET_CHANGED) from error
        if checked == "folder":
            raise TargetNotActionableError(
                "this input takes a folder; Max uploads files only. "
                "Choose an input that takes files, then call browser_upload again"
            )
        facts = cast(list[object], checked) if isinstance(checked, list) else []
        if len(facts) != 2 or not all(isinstance(fact, bool) for fact in facts):
            if ref is None:
                raise TargetNotActionableError(
                    "the file chooser's input is not a file input any more; open it again"
                )
            raise TargetNotActionableError(
                f"ref {ref} is not a file input; click it with browser_act to open its file "
                "chooser, then call browser_upload without a ref"
            )
        multiple, connected = facts[0] is True, facts[1] is True
        if not connected and ref is not None:
            raise TargetNotActionableError(
                f"ref {ref} is a file input that is no longer in the page; look again and "
                "use the input the page shows now, or click its upload control with "
                "browser_act and answer the chooser it opens"
            )
        return FileInputCheck(multiple=multiple, detached=not connected)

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
                raise closed_upload_error(reason) from error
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
        never paths. Before the fill, still before the refusal
        read, the in-page record is installed on the handle; after
        a successful fill it is read once, bounded like the other
        steps. It says whether the input was in the page when the
        files were given: a page that took the files and then
        removed or replaced the input reads as a success, an input
        already out of the page reads as replaced, and no record
        (no event matching the files reached the listener) or a
        failed read is unconfirmed.
        """
        if await self._owner_frame(handle) is None:
            raise ApprovalTargetChangedError(TARGET_CHANGED)
        await self._give_with_record(
            handle, files, refusal, lambda: handle.set_input_files(files, timeout=self._timeout_ms)
        )

    async def answer_chooser(
        self,
        chooser: FileChooser,
        files: list[FilePayload],
        refusal: UploadRefusal,
        detached: bool = False,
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
        was checked. The chooser element gets the same in-page
        record as the fill path, installed before the refusal read
        and read once after a successful answer. ``detached`` says
        the element was already out of the page when the upload
        started -- the page opened the chooser from it -- so the
        record reading out of the page is that case, not replaced.
        """
        if await self._owner_frame(chooser.element) is None:
            raise BrowserDriverError("the file chooser is gone; open it again")
        await self._give_with_record(
            chooser.element,
            files,
            refusal,
            lambda: chooser.set_files(files, timeout=self._timeout_ms),
            detached=detached,
        )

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
                raise closed_upload_error(reason) from error
            return None
