"""What browser_upload saw before the gate, and the recheck after it (task 327).

Split out of ``browser_files.py`` in round 7 for the size limit:
``capture`` reads the starting point in one lock hold, ``recheck``
reads it again after the decision, under the same lock hold as the
upload itself.
"""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import ElementHandle, FileChooser

from maxd.agent.tools.browser_read import changed
from maxd.agent.tools.gate import GateDecision, refused_result_off_loop
from maxd.agent.tools.registry import ToolResult
from maxd.approvals.summary import site_origin
from maxd.browser.driver import (
    ApprovalTargetChangedError,
    BrowserClosedError,
    BrowserDriverError,
    ElementRef,
    StaleRefError,
    TargetNotActionableError,
)
from maxd.browser.driver.inputs import FileInputCheck, InputFrame
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView, ViewToken

NO_CHOOSER = (
    "No file chooser is open. Click the page's upload control with browser_act first; "
    "the result says when the page opened a file chooser."
)
NOT_ISSUED = "Look again and use an element from the latest browser view."
NO_DROP_TARGET = "To drop files, give the drop zone's ref from the latest browser view."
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
    """What the upload saw before the gate: token, chooser, top page and input frame.

    ``top_url`` is the top page the decision is tied to (the issued page
    for a ref, the chooser's page for a chooser) and ``frame`` is the
    frame holding the input, whose origin the card shows. Both are read
    again after the decision, under the same lock hold as the upload.
    """

    token: ViewToken
    chooser: FileChooser | None
    downloads: Path
    top_url: str
    element: ElementRef | None
    ref: str | None
    frame: InputFrame
    #: ``site_origin(frame.url)``, computed in Python: the origin the
    #: download rule compares, and the Site row's host source.
    origin: str
    #: Whether the input takes several files, read at capture (the
    #: ref's live ``multiple``, the chooser's ``is_multiple()``), so
    #: several files to a one-file input are refused before the
    #: approval card, not after it (round 8). The file-input check
    #: itself runs at capture on both paths, so a folder input is
    #: refused before the card too (round 9).
    multiple: bool
    #: Kept download name -> (origin the file came from, the kept
    #: file's device, its inode): ``site_origin`` of the source URL
    #: RunFiles recorded when the download started, so it compares
    #: alike with ``origin`` (task 398). A ``None`` origin, no entry,
    #: or a file whose identity is not the recorded one is a download
    #: of unknown origin: a source with no origin Max can spell, a
    #: file Max did not see arrive, or another file renamed over the
    #: kept name.
    download_origins: dict[str, tuple[str | None, int, int]]
    #: Whether the files go on this element as a drop (task 504): a page
    #: with a drop zone and no file input. Then the element is not checked
    #: as a file input, it takes any number of files, and the driver
    #: dispatches ``dragenter``, ``dragover`` and ``drop`` on it.
    drop: bool = False
    #: The chooser's input was already out of the page at capture:
    #: the page opened the chooser from it (often never attached),
    #: so it takes the files and the record reading out of the
    #: page is not a replaced input (task 503). Always ``False``
    #: on the ref path, where a detached input is refused.
    detached: bool = False


def single_file_refusal(count: int) -> str:
    """Several files to a one-file input, refused before anything is sent.

    Playwright raises that error before setting anything, so letting
    it reach the fill read as "the page may already have the files"
    and hid the real reason (round 8).
    """
    return (
        f"You gave {count} files, but this input takes one file. "
        "Call browser_upload with one file at a time, or choose an input "
        "that takes several files."
    )


async def _checked_multiple(
    view: BrowserView, handle: ElementHandle, ref: str | None
) -> FileInputCheck | ToolResult:
    """The captured input's ``multiple``, or why the upload cannot start.

    The file-input check runs at capture on both paths (rounds 8
    and 9): it reports ``multiple`` for the before-the-card count
    refusal, and an input that is not a file input, or takes a
    folder, is refused before the owner is asked, not after. The
    caller passes the handle itself, never an Optional to guess
    from, and releases it after a refusal when the capture owns it
    (the ref path's handle, not the chooser's element).
    """
    try:
        return await view.check_file_input(handle, ref)
    except BrowserClosedError as error:
        return ToolResult(str(error), True)
    except TargetNotActionableError as error:
        return ToolResult(str(error), True)
    except BrowserDriverError:
        return ToolResult("The browser could not read this page; look again.", True)


async def capture(
    browser: BrowserService, view: BrowserView, run_id: str, ref: str | None, *, drop: bool = False
) -> UploadStart | ToolResult:
    """The upload's starting point, read in one lock hold, or why it cannot start.

    A drop (task 504) takes the element's ref and nothing else: there is no
    chooser, the element is not checked as a file input, and it takes any
    number of files. The frame, the origin and the handle are read the same
    way, so the card's site and the post-decision identity checks stay the
    ones a file input gets.
    """
    async with browser.actions(run_id):
        token = view.token()
        chooser = view.chooser()
        downloads = view.downloads_dir()
        download_origins = {
            name: (site_origin(url) or None if url is not None else None, device, inode)
            for name, (url, device, inode) in view.download_sources().items()
        }
        element = None if ref is None else view.issued_ref(ref)
        if drop and ref is None:
            return ToolResult(NO_DROP_TARGET, True)
        if ref is not None:
            if element is None:
                return ToolResult(NOT_ISSUED, True)
            top_url = view.issued_url()
            try:
                frame = await view.input_frame(ref, element)
            except StaleRefError:
                return ToolResult(NOT_ISSUED, True)
            except BrowserClosedError as error:
                return ToolResult(str(error), True)
            except BrowserDriverError as error:
                return ToolResult(f"The browser could not read this page: {error}.", True)
            if frame.handle is None:
                raise RuntimeError("input_frame returned no handle for a ref upload")
            if drop:
                multiple = True
                detached = False
            else:
                checked = await _checked_multiple(view, frame.handle, ref)
                if isinstance(checked, ToolResult):
                    await view.dispose_handle(frame.handle)
                    return checked
                multiple = checked.multiple
                detached = checked.detached
        elif chooser is not None:
            top_url = chooser.page.url
            # Playwright's own read for the count; the check below
            # runs at capture too, so a folder input is refused
            # before the card on this path as well (round 9).
            multiple = chooser.is_multiple()
            checked = await _checked_multiple(view, chooser.element, None)
            if isinstance(checked, ToolResult):
                return checked
            detached = checked.detached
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
    return UploadStart(
        token,
        chooser,
        downloads,
        top_url,
        element,
        ref,
        frame,
        origin,
        multiple,
        download_origins,
        drop,
        detached,
    )


async def recheck(
    view: BrowserView, start: UploadStart, decision: GateDecision, count: int
) -> ToolResult | None:
    """The post-decision checks, under the same lock hold as the upload.

    The page may have navigated while the gate waited or the files
    were read: the top page must still be the one the decision saw,
    and the frame holding the input must still be the frame on the
    card, by URL. Anything else is target-changed, and nothing is
    uploaded yet. The bounded file-input check is here too, not in
    the fill (round 5), on the chooser's element as well as the
    ref's handle, and ``count`` is judged against the live
    ``multiple`` again (round 8): Playwright raises those errors
    before setting anything, and the fill would call them
    unconfirmed. An input that turned into a folder input, or was
    re-rendered and detached, while the gate waited is refused
    here too (round 9). The live refusal is read last, after every
    await; ``fill_file_input`` says what can still happen after it.
    """
    if view.changed_since(start.token) or (
        start.element is None and view.chooser() is not start.chooser
    ):
        return changed()
    try:
        current = await view.current_url()
    except BrowserClosedError as error:
        return ToolResult(str(error), True)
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
    handle = start.frame.handle
    if handle is None and start.chooser is not None:
        handle = start.chooser.element
    # A drop target is not a file input (task 504): its own live check runs
    # in the driver, right before the events, under this same lock.
    if handle is not None and not start.drop:
        try:
            checked = await view.check_file_input(handle, start.ref)
        except BrowserClosedError as error:
            return ToolResult(str(error), True)
        except TargetNotActionableError as error:
            return ToolResult(str(error), True)
        except ApprovalTargetChangedError:
            return changed()
        except BrowserDriverError as error:
            return ToolResult(f"The browser could not give the page the files: {error}.", True)
        if checked.detached and not start.detached:
            # In the page when the card was shown, out of it now:
            # not the never-attached chooser input (task 503).
            return ToolResult(
                "The file input is no longer in the page; look again and call "
                "browser_upload again with the input the page shows now, or click "
                "its upload control and answer the chooser it opens.",
                True,
            )
        if count > 1 and not checked.multiple:
            return ToolResult(single_file_refusal(count), True)
    if denied := await refused_result_off_loop(decision, "Max did not allow this upload."):
        return denied
    return None
