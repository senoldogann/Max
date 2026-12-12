"""What browser_upload saw before the gate, and the recheck after it (task 327).

Split out of ``browser_files.py`` in round 7 for the size limit:
``capture`` reads the starting point in one lock hold, ``recheck``
reads it again after the decision, under the same lock hold as the
upload itself.
"""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import FileChooser

from maxd.agent.tools.browser_read import changed
from maxd.agent.tools.gate import GateDecision
from maxd.agent.tools.registry import ToolResult
from maxd.approvals.summary import site_origin
from maxd.browser.driver import (
    ApprovalTargetChangedError,
    BrowserClosedError,
    BrowserDriverError,
    ElementRef,
    StaleRefError,
)
from maxd.browser.driver.inputs import InputFrame
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView

NO_CHOOSER = (
    "No file chooser is open. Click the page's upload control with browser_act first; "
    "the result says when the page opened a file chooser."
)
NOT_ISSUED = "Look again and use an element from the latest browser view."
_NO_SITE = (
    "The frame holding the file input has no site of its own (it is an "
    "about:blank, about:srcdoc, data: or blob: frame), so Max cannot "
    "show where the file would go and will not upload to it."
)
#: The frame URL schemes an upload may go to; anything else (about:blank,
#: about:srcdoc, data:, blob:, javascript:) has no site for the card.
_FRAME_SCHEMES = frozenset({"http", "https", "file"})


@dataclass(frozen=True, slots=True)
class UploadStart:
    """What the upload saw before the gate: epoch, chooser, top page and input frame.

    ``top_url`` is the top page the decision is tied to (the issued page
    for a ref, the chooser's page for a chooser) and ``frame`` is the
    frame holding the input, whose origin the card shows. Both are read
    again after the decision, under the same lock hold as the upload.
    """

    epoch: int
    chooser: FileChooser | None
    downloads: Path
    top_url: str
    element: ElementRef | None
    ref: str | None
    frame: InputFrame
    #: ``site_origin(frame.url)``, computed in Python: the Site row.
    origin: str


async def capture(
    browser: BrowserService, view: BrowserView, run_id: str, ref: str | None
) -> UploadStart | ToolResult:
    """The upload's starting point, read in one lock hold, or why it cannot start."""
    async with browser.actions(run_id):
        epoch = view.epoch
        chooser = view.chooser()
        downloads = view.downloads_dir()
        element = None if ref is None else view.issued_ref(ref)
        if ref is not None:
            if element is None:
                return ToolResult(NOT_ISSUED, True)
            top_url = view.issued_url()
            try:
                frame = await view.input_frame(ref, element)
            except StaleRefError:
                return ToolResult(NOT_ISSUED, True)
            except BrowserDriverError as error:
                return ToolResult(f"The browser could not read this page: {error}.", True)
        elif chooser is not None:
            top_url = chooser.page.url
            try:
                frame = await view.chooser_frame(chooser)
            except BrowserClosedError as error:
                return ToolResult(str(error), True)
            except BrowserDriverError as error:
                return ToolResult(f"The browser could not read this page: {error}.", True)
        else:
            return ToolResult(NO_CHOOSER, True)
    origin = site_origin(frame.url)
    if urlsplit(frame.url).scheme.lower() not in _FRAME_SCHEMES or not origin:
        # No page script decides the Site row (task 327 round 4): the
        # frame is Playwright's and the origin is computed here from
        # its URL. A frame that is not http, https or file
        # (about:blank, about:srcdoc, data:, blob:, javascript:) has
        # no site to put on the card, so no upload. A sandboxed
        # http(s) frame keeps its true site: the document came from
        # that server (task 327 round 5).
        if frame.handle is not None:
            await view.dispose_handle(frame.handle)
        return ToolResult(_NO_SITE, True)
    return UploadStart(epoch, chooser, downloads, top_url, element, ref, frame, origin)


async def recheck(
    view: BrowserView, start: UploadStart, decision: GateDecision
) -> ToolResult | None:
    """The post-decision checks, under the same lock hold as the upload.

    The page may have navigated while the gate waited or the files
    were read: the top page must still be the one the decision saw,
    and the frame holding the input (the captured handle, or the
    chooser's element) must still be the frame on the card, by URL.
    Anything else is the target-changed result, and nothing is
    uploaded yet: the fill's own failure shapes (unconfirmed, closed)
    are the driver's, after this returns. The file-input check is
    here too, bounded, not in the fill: evaluate has no timeout, so
    a busy frame could hold it past a take-over and still deliver
    (round 5). The decision's live refusal (the owner took control,
    the run was stopped) is read last, after every await, so nothing
    is awaited between it and the upload except the upload itself,
    whose every wait is bounded (round 7).
    """
    if view.epoch != start.epoch or (start.element is None and view.chooser() is not start.chooser):
        return changed()
    try:
        current = await view.current_url()
    except BrowserDriverError:
        return changed()
    if current != start.top_url:
        return changed()
    try:
        if start.frame.handle is not None:
            frame_url = await view.handle_frame_url(start.frame.handle)
        elif start.chooser is not None:
            frame_url = (await view.chooser_frame(start.chooser)).url
        else:
            return changed()
    except BrowserClosedError as error:
        return ToolResult(str(error), True)
    except BrowserDriverError:
        return changed()
    if frame_url != start.frame.url:
        return changed()
    if start.frame.handle is not None and start.ref is not None:
        try:
            await view.check_file_input(start.frame.handle, start.ref)
        except BrowserClosedError as error:
            return ToolResult(str(error), True)
        except ApprovalTargetChangedError:
            return changed()
        except BrowserDriverError as error:
            return ToolResult(f"The browser could not give the page the files: {error}.", True)
    if denied := decision.refusal("Max did not allow this upload."):
        return ToolResult(denied, True)
    return None
