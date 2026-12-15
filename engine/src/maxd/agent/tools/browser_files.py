"""Browser file tools on the run's own tab: upload files, take a screenshot (tasks 257, 327).

Downloads need no tool: a download a run's tab starts lands in the run's folder and is reported in
the next result (see ``maxd.browser.driver.files``). An upload answers the page's file chooser, or
fills a file input by its ref. Only a file the run itself downloaded, given back to the origin it
came from, goes as web browsing; any other file, and a download given to a different origin or one
whose origin is unknown, is a send the owner approves, one per call for a file outside the downloads
(see ``maxd.agent.tools.upload_plan``), and it always asks, Full Auto included, with both sites on
the card (task 398). Hidden files and Max's own data are refused, a symbolic link
is judged by its target, and a file with more than one hard link is refused (task 395). The card
names the origin of the frame holding the input, computed in Python from Playwright's frame URL
(through the chooser's element or the ref), never from page script a page can overwrite; a frame
whose URL is not http, https or file has no site to show and is refused before the gate. On the
ref path one element handle is held from capture to upload: that frame is checked again after the
decision and the read, immediately before the upload, under the same lock, and the upload fills
the same handle, so no ref is resolved after the gate and an iframe that navigated to another
origin cannot receive the file under the same ref (task 327 round 5). Several files to an input
that takes one and a folder (``webkitdirectory``) input are refused before the approval card, from
the input check at capture on both paths, and judged again in the recheck, where an input replaced
while the card waited is refused saying it is no longer in the page; a chooser input already out
of the page at capture (often never attached) takes the files, and the card and result name that
(task 503). Every wait in the fill and the chooser answer is bounded, the live refusal is read
again between the fill's two bounded steps, and a failure after the bytes may have left says the
page may already have the files, never that nothing was uploaded (rounds 7 and 8). Before the fill
a record is installed on the input itself and read once after it: it says whether the input was in
the page when the files were given, so a page that took the files and then removed or replaced the
input is a success, an input already out of the page is its own result, and no record is
unconfirmed. After the last refusal check a file can still land within one bounded step. A take-
over during that step puts its note on the result. A Stop cancels the call (the file may still
land). A policy change to Block in that window is not reported. A screenshot is a look: the whole
tab, or one element of the latest view cropped by its ref. A run that registered a secret gets the
whole tab with its secret fields masked, and an element screenshot is refused (task 310); on a host
the run filled a secret on, every screenshot is refused for the rest of the run (task 359).
"""

import logging
from pathlib import Path
from typing import Annotated, cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import FilePayload
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_read import changed, gated_read
from maxd.agent.tools.browser_upload_checks import (
    NO_DROP_TARGET,
    NOT_ISSUED,
    UploadStart,
    capture,
    recheck,
    single_file_refusal,
)
from maxd.agent.tools.gate import Gate, ToolTarget, refused_result_off_loop
from maxd.agent.tools.registry import JsonObject, ToolImage, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.upload_plan import UploadPlan
from maxd.agent.tools.upload_read import UploadFiles
from maxd.approvals.summary import clean_label
from maxd.browser.driver import (
    ApprovalTargetChangedError,
    BrowserClosedError,
    BrowserDriverError,
    ElementRef,
    UploadRefusedError,
    UploadReplacedError,
    UploadUnconfirmedError,
)
from maxd.browser.driver.files_logic import format_size
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.driver.types import Screenshot
from maxd.browser.failures import closed_hint, log_browser_failure
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView

_LOG = logging.getLogger(__name__)

_MOVED = "A file changed on disk while Max was asking; call browser_upload again."
_UNSHOWABLE_NAME = (
    "Max cannot show that file name on the approval card exactly as it "
    "is (it has characters the card would change), so Max will not "
    "upload it. Ask the owner to rename or copy the file to a name Max "
    "can show exactly, then call browser_upload again."
)
_UNSHOWABLE_ROW = (
    "Those file names together are longer than the approval card's "
    "Files row shows, so Max will not upload them in one call. Upload "
    "the files in smaller groups, then call browser_upload again."
)
_REF = Field(
    default=None,
    min_length=1,
    max_length=32,
    description="A ref from the latest browser view or browser_find.",
)


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Upload(_NoArguments):
    files: list[Annotated[str, Field(min_length=1, max_length=4096)]] = Field(
        min_length=1, max_length=10
    )
    ref: str | None = _REF
    drop: bool = Field(
        default=False,
        description="Drop the files on ref (a drop zone) instead of filling it.",
    )


class _Screenshot(_NoArguments):
    ref: str | None = _REF


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _files_row(plan: UploadPlan) -> str:
    """The card's Files row for a plan, exactly as the card shows it."""
    if plan.other_files:
        only = plan.other_files[0]
        return f"{only.real} ({format_size(only.size)})"
    return ", ".join(file.real.name for file in plan.browsing_files)


def _target(start: UploadStart, plan: UploadPlan) -> ToolTarget:
    """The gate's view of an upload: a send for any file outside the run's downloads.

    The card names the file's whole resolved path and its size; the origin
    of the frame holding the input is the site the file goes to. A run
    download is a send too when it goes anywhere but back to the origin
    it came from (task 398): a page on another site may be the one
    telling the run to hand it a file the run downloaded while signed
    in elsewhere, so it reaches the gate as ``upload``, which always
    asks, and the card names where each file came from. A download
    whose origin is unknown counts as another site's, and so does a
    file under a kept download's name whose device and inode are not
    the recorded ones: the name alone never carries the origin, so a
    download renamed over another's name inherits nothing. A drop (task 504)
    also names the drop zone, so the owner sees where it lands; a
    chooser whose input is not in the page is named as what is known:
    the page opened the chooser (task 503).
    """
    element = start.element
    if element is not None:
        role = element.role
    elif start.detached:
        role = "file chooser the page opened (its input is not in the page)"
    else:
        role = "file chooser"
    sources: list[str | None] = []
    for file in plan.browsing_files:
        origin, device, inode = start.download_origins.get(file.real.name, (None, -1, -1))
        source = origin if (device, inode) == (file.device, file.inode) else None
        if source not in sources:
            sources.append(source)
    elsewhere = any(source != start.origin for source in sources)
    action = "upload" if plan.other_files or elsewhere else "upload_run_file"
    return ToolTarget(
        start.origin,
        action,
        role,
        _files_row(plan),
        drop_target=_drop_zone(element) if start.drop else None,
        downloaded_from=tuple(sources),
    )


def _drop_zone(element: ElementRef | None) -> str | None:
    """The card's Control row for a drop: the zone's role and accessible name."""
    if element is None:
        return None
    name = clean_label(element.name, 100)
    return f'{element.role} "{name}"' if name else element.role


def _unshowable(plan: UploadPlan) -> str | None:
    """Why the card cannot show a file exactly as it would be sent, or ``None``.

    The card cleans labels (a double space, a tab or a control character
    does not survive) and cuts the Files row at 300 characters, so the
    row exactly as ``_target`` builds it (several run-download names
    joined into one row, task 327 round 4) is checked against what the
    card shows and refused before the gate when either would change it:
    the owner must approve the file that is sent, spelled as it is sent
    (task 327). The two refusals differ (task 327 round 5): a name the
    card would change is the owner's to rename or copy; a joined row
    that is only too long is the model's to split into smaller groups.
    """
    row = _files_row(plan)
    if clean_label(row, max(len(row), 300)) != row:
        return _UNSHOWABLE_NAME
    if len(row) > 300:
        return _UNSHOWABLE_ROW
    return None


def _uploaded(payloads: list[FilePayload], element: str | None, start: UploadStart) -> str:
    """What was sent: each file's name and the bytes the page got."""
    named = ", ".join(
        f'"{payload["name"]}" ({format_size(len(payload["buffer"]))})' for payload in payloads
    )
    if start.drop:
        # A drop only says the events reached the page: whether the page's
        # own handler used the files is for the agent to look at (task 504).
        zone = "the drop zone" if element is None else f"the drop zone {element}"
        return f"Max dropped {named} on {zone}. Look at the page to see what it did with the files."
    if element is not None:
        into = f"the file input {element}"
    elif start.detached:
        into = "the chooser the page opened (its input is not in the page)"
    else:
        into = "the page's file chooser"
    return f"Max gave {into}: {named}. Look at the page to see what it did with the files."


class BrowserFileTools:
    def __init__(self, browser: BrowserService, gate: Gate, files: UploadFiles) -> None:
        self._browser = browser
        self._gate = gate
        self._files = files

    @classmethod
    def on_this_mac(
        cls, browser: BrowserService, gate: Gate, home: Path, data_dir: Path
    ) -> "BrowserFileTools":
        return cls(browser, gate, UploadFiles.on_this_mac(home, data_dir))

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "browser_upload",
                        "Give files to the page. With a ref, fill that file input directly; "
                        "without one, answer the file chooser the page opened (click its "
                        "upload control with browser_act first). Name files the run "
                        "downloaded by their bare names; those go without asking only "
                        "back to the site they came from, and to any other site the "
                        "owner approves them as a send. Any other file needs its "
                        "absolute path, goes on its own, and the owner approves it as "
                        "a send. Hidden files and Max's own data are refused. "
                        "For a drop zone, give its ref with drop.",
                        _Upload,
                    ),
                    self.upload,
                ),
                (
                    _spec(
                        "browser_screenshot",
                        "Take a PNG of the run's tab as it looks now, or of one element by "
                        "its ref, to show the owner or to see a chart, canvas or image the "
                        "page text does not describe. A whole-tab picture carries the "
                        "latest view's refs as small orange badges on the elements they "
                        "name; read and act on pages with browser_look.",
                        _Screenshot,
                    ),
                    self.screenshot,
                ),
            )
        )

    async def screenshot(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            ref = _Screenshot.model_validate(arguments).ref
        except ValidationError:
            return ToolResult("browser_screenshot takes an optional ref.", True)

        async def take(view: BrowserView, approved: ApprovedRead) -> ToolResult:
            if refusal := run.activity.screenshot_refusal(approved.url):
                return ToolResult(refusal, True)
            element = None
            if ref is not None:
                issued = view.issued_ref(ref)
                if issued is None or await view.current_url() != view.issued_url():
                    return ToolResult(NOT_ISSUED, True)
                element = (ref, issued)
            if not run.activity.has_secrets():
                shot = await view.screenshot(element, approved)
            elif element is not None:
                # The mask covers the whole tab only; an element shot of a
                # run that registered a secret is refused, never unmasked.
                return ToolResult(
                    "Max did not allow this screenshot: an element screenshot cannot mask "
                    "the secret fields. Call browser_screenshot without a ref.",
                    True,
                )
            else:
                masked = await self._masked_screenshot(run, view, approved)
                if isinstance(masked, ToolResult):
                    return masked
                shot = masked
            what = "the run's tab" if ref is None else f"the element {ref}"
            text = f"A PNG of {what}, saved in this run's folder as {shot.path.name}."
            return ToolResult(text, False, (ToolImage(shot.png, "image/png"),))

        return await gated_read(
            self._browser,
            self._gate,
            run,
            "browser_screenshot",
            "Max did not allow this screenshot.",
            take,
        )

    async def _masked_screenshot(
        self, run: RunContext, view: BrowserView, approved: ApprovedRead
    ) -> Screenshot | ToolResult:
        """The whole tab with the secret fields masked, or a refusal (task 310)."""
        # A run that registered a secret masks every password
        # and filled secret field; if the mask cannot be built
        # the screenshot is refused rather than taken unmasked.
        try:
            session = await self._browser.session()
            snapshot = await session.approved_snapshot(run.run_id, approved)
            approved.verify(snapshot.url, snapshot.served_from)
        except BrowserDriverError as error:
            _LOG.warning(
                "screenshot_mask_failed",
                extra={"run_id": run.run_id, "error": type(error).__name__},
            )
            return ToolResult(
                "Max did not allow this screenshot: the secret fields could not be masked.",
                True,
            )
        try:
            shot = await view.screenshot_masked(snapshot.secret_refs, approved)
        except (BrowserDriverError, PlaywrightError) as error:
            _LOG.warning(
                "screenshot_mask_failed",
                extra={"run_id": run.run_id, "error": type(error).__name__},
            )
            return ToolResult(
                "Max did not allow this screenshot: the secret fields could not be masked.",
                True,
            )
        return shot

    async def upload(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            parsed = _Upload.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give browser_upload between one and ten files.", True)
        view = self._browser.view(run.run_id, run.activity.redact)
        if parsed.drop and parsed.ref is None:
            return ToolResult(NO_DROP_TARGET, True)
        start = await capture(self._browser, view, run.run_id, parsed.ref, drop=parsed.drop)
        if isinstance(start, ToolResult):
            return start
        try:
            return await self._upload_captured(run, parsed, view, start)
        finally:
            # The one handle from capture to upload is released when
            # the call ends, on every path (task 327 round 5).
            if start.frame.handle is not None:
                await view.dispose_handle(start.frame.handle)

    async def _upload_captured(
        self, run: RunContext, parsed: _Upload, view: BrowserView, start: UploadStart
    ) -> ToolResult:
        plan = await self._files.plan(parsed.files, start.downloads)
        if isinstance(plan, str):
            return ToolResult(plan, True)
        if unshowable := _unshowable(plan):
            return ToolResult(unshowable, True)
        if len(parsed.files) > 1 and not start.multiple:
            return ToolResult(single_file_refusal(len(parsed.files)), True)
        decision = await self._gate.check(run, "browser_upload", _target(start, plan))
        async with self._browser.actions(run.run_id):
            if denied := await refused_result_off_loop(decision, "Max did not allow this upload."):
                return denied
            # The files are judged again: one may have moved or become a link meanwhile.
            again = await self._files.plan(parsed.files, start.downloads)
            if again != plan:
                return ToolResult(again if isinstance(again, str) else _MOVED, True)
            payloads = await self._files.payloads(plan)
            if isinstance(payloads, str):
                return ToolResult(payloads, True)
            # The frame is rechecked after the read, immediately before
            # the upload (task 327 round 4): checked before the re-plan
            # and the read, it could be 35 s stale at the upload.
            if refused := await recheck(view, start, decision, len(parsed.files)):
                return refused
            try:
                # The decision's live refusal travels into the fill
                # as a callable (round 8): the driver reads it again
                # between its two bounded steps, so a take-over
                # during the first step delivers nothing.
                def refusal() -> str | None:
                    return decision.refusal("Max did not allow this upload.")

                if start.drop and start.frame.handle is not None:
                    await view.drop_files(start.frame.handle, payloads, refusal)
                elif parsed.ref is not None and start.frame.handle is not None:
                    await view.fill_file_input(start.frame.handle, payloads, refusal)
                elif start.chooser is not None:
                    await view.upload(start.chooser, payloads, refusal, start.detached)
            except ApprovalTargetChangedError:
                return changed()
            except UploadRefusedError as error:
                # Refused between the upload's steps: a Block or an
                # owner take-over records its event (task 387).
                return ToolResult(str(error), True, refusal=decision.dispatch_refusal())
            except (
                UploadUnconfirmedError,
                UploadReplacedError,
                BrowserClosedError,
            ) as error:
                return ToolResult(str(error), True)
            except BrowserDriverError as error:
                return ToolResult(f"The browser could not give the page the files: {error}.", True)
            except PlaywrightError as error:
                reason = log_browser_failure("browser_upload", error)
                return ToolResult(
                    f"The browser could not give the page the files: {reason}."
                    f"{closed_hint(reason)}",
                    True,
                )
        return ToolResult(_uploaded(payloads, parsed.ref, start), False)
