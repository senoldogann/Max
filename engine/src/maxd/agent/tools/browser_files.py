"""Browser file tools on the run's own tab: upload files, take a screenshot (tasks 257, 327).

Downloads need no tool: a download a run's tab starts lands in the run's
folder and is reported in the next result (see ``maxd.browser.driver.files``).
An upload answers the page's file chooser, or fills a file input by its ref.
Only a file the run itself downloaded goes as web browsing; any other file
is a send the owner approves, one per call (see
``maxd.agent.tools.upload_plan``), and it always asks, Full Auto included.
Hidden files and Max's own data are refused, and a link is judged by its
target. The card names the origin of the frame holding the input, read
through the chooser's element or the ref, and that frame is checked again
after the decision, under the same lock as the upload. A screenshot is a
look: the whole tab, or one element of the latest view cropped by its ref.
Refusing a screenshot while the page holds a password the vault filled is
not applied here; task 310 applies it (PR #321).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, cast

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import FileChooser, FilePayload
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_failures import closed_hint, log_browser_failure
from maxd.agent.tools.browser_read import changed, gated_read
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolImage, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.upload_plan import UploadPlan
from maxd.agent.tools.upload_read import UploadFiles
from maxd.approvals.summary import clean_label, site_origin
from maxd.browser.driver import BrowserDriverError, ElementRef, StaleRefError
from maxd.browser.driver.files import InputFrame
from maxd.browser.driver.files_logic import format_size
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView

_MOVED = "A file changed on disk while Max was asking; call browser_upload again."
_NO_CHOOSER = (
    "No file chooser is open. Click the page's upload control with browser_act first; "
    "the result says when the page opened a file chooser."
)


_NOT_ISSUED = "Look again and use an element from the latest browser view."
_NO_SITE = (
    "The frame holding the file input has no site of its own, so Max cannot "
    "show where the file would go and will not upload to it."
)
_UNSHOWABLE = (
    "That file name has characters Max cannot show on the approval card "
    "exactly as they are, so Max will not upload it."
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


class _Screenshot(_NoArguments):
    ref: str | None = _REF


@dataclass(frozen=True, slots=True)
class _Start:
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


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _target(origin: str, plan: UploadPlan, element: ElementRef | None) -> ToolTarget:
    """The gate's view of an upload: a send for any file outside the run's downloads.

    The card names the file's whole resolved path and its size; the origin
    of the frame holding the input is the site the file goes to.
    """
    role = "file chooser" if element is None else element.role
    if plan.other_files:
        only = plan.other_files[0]
        return ToolTarget(origin, "upload", role, f"{only.real} ({format_size(only.size)})")
    names = ", ".join(file.real.name for file in plan.browsing_files)
    return ToolTarget(origin, "upload_run_file", role, names)


def _unshowable(plan: UploadPlan) -> str | None:
    """Why the card cannot show a file exactly as it would be sent, or ``None``.

    The card cleans labels (a double space, a tab or a control character
    does not survive), so a path or name the cleaning would change is
    refused before the gate: the owner must approve the file that is sent,
    spelled as it is sent (task 327).
    """
    shown = [str(file.real) for file in plan.other_files]
    shown += [file.real.name for file in plan.browsing_files]
    if any(clean_label(text, 300) != text for text in shown):
        return _UNSHOWABLE
    return None


def _uploaded(payloads: list[FilePayload], element: str | None) -> str:
    """What was sent: each file's name and the bytes the page got."""
    named = ", ".join(
        f'"{payload["name"]}" ({format_size(len(payload["buffer"]))})' for payload in payloads
    )
    into = "the page's file chooser" if element is None else f"the file input {element}"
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
                        "downloaded by their bare names; only those go without asking. "
                        "Any other file needs its absolute path, goes on its own, and "
                        "the owner approves it as a send. Hidden files and Max's own "
                        "data are refused.",
                        _Upload,
                    ),
                    self.upload,
                ),
                (
                    _spec(
                        "browser_screenshot",
                        "Take a PNG of the run's tab as it looks now, or of one element by "
                        "its ref, to show the owner or to see a chart, canvas or image the "
                        "page text does not describe. It gives no refs: read and act on "
                        "pages with browser_look.",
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

        async def take(view: BrowserView) -> ToolResult:
            # TODO(task 310): refuse while the run's page has a password field the vault
            # filled; main has no vault fill (fill_secret) in the browser yet.
            element = None
            if ref is not None:
                issued = view.issued_ref(ref)
                if issued is None or await view.current_url() != view.issued_url():
                    return ToolResult(_NOT_ISSUED, True)
                element = (ref, issued)
            shot = await view.screenshot(element)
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

    async def _capture(
        self, view: BrowserView, run: RunContext, parsed: _Upload
    ) -> _Start | ToolResult:
        """The upload's starting point, read in one lock hold, or why it cannot start."""
        async with self._browser.actions(run.run_id):
            epoch = view.epoch
            chooser = view.chooser()
            downloads = view.downloads_dir()
            element = None if parsed.ref is None else view.issued_ref(parsed.ref)
            if parsed.ref is not None:
                if element is None:
                    return ToolResult(_NOT_ISSUED, True)
                top_url = view.issued_url()
                try:
                    frame = await view.input_frame(parsed.ref, element)
                except StaleRefError:
                    return ToolResult(_NOT_ISSUED, True)
                except BrowserDriverError as error:
                    return ToolResult(f"The browser could not read this page: {error}.", True)
            elif chooser is not None:
                top_url = chooser.page.url
                try:
                    frame = await view.chooser_frame(chooser)
                except BrowserDriverError as error:
                    return ToolResult(f"The browser could not read this page: {error}.", True)
            else:
                return ToolResult(_NO_CHOOSER, True)
        if site_origin(frame.origin) != frame.origin:
            # An opaque origin ("null": sandboxed, data:) or one Max cannot
            # spell: there is no site to put on the card, so no upload.
            return ToolResult(_NO_SITE, True)
        return _Start(epoch, chooser, downloads, top_url, element, parsed.ref, frame)

    async def _recheck(
        self, view: BrowserView, start: _Start, decision: GateDecision
    ) -> ToolResult | None:
        """The post-decision checks, under the same lock hold as the upload.

        The page may have navigated while the gate waited: the top page
        must still be the one the decision saw, and the frame holding the
        input (by ref or through the chooser's element) must still be the
        frame on the card, URL and origin alike. Anything else is the
        target-changed result, and nothing is uploaded.
        """
        if view.epoch != start.epoch or (
            start.element is None and view.chooser() is not start.chooser
        ):
            return changed()
        if denied := decision.refusal("Max did not allow this upload."):
            return ToolResult(denied, True)
        try:
            current = await view.current_url()
        except BrowserDriverError:
            return changed()
        if current != start.top_url:
            return changed()
        try:
            if start.element is not None and start.ref is not None:
                frame = await view.input_frame(start.ref, start.element)
            elif start.chooser is not None:
                frame = await view.chooser_frame(start.chooser)
            else:
                return changed()
        except BrowserDriverError:
            return changed()
        if frame != start.frame:
            return changed()
        return None

    async def upload(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            parsed = _Upload.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give browser_upload between one and ten files.", True)
        view = self._browser.view(run.run_id)
        start = await self._capture(view, run, parsed)
        if isinstance(start, ToolResult):
            return start
        plan = await self._files.plan(parsed.files, start.downloads)
        if isinstance(plan, str):
            return ToolResult(plan, True)
        if unshowable := _unshowable(plan):
            return ToolResult(unshowable, True)
        decision = await self._gate.check(
            run, "browser_upload", _target(start.frame.origin, plan, start.element)
        )
        async with self._browser.actions(run.run_id):
            if refused := await self._recheck(view, start, decision):
                return refused
            # The files are judged again: one may have moved or become a link meanwhile.
            again = await self._files.plan(parsed.files, start.downloads)
            if again != plan:
                return ToolResult(again if isinstance(again, str) else _MOVED, True)
            payloads = await self._files.payloads(plan)
            if isinstance(payloads, str):
                return ToolResult(payloads, True)
            try:
                if parsed.ref is not None and start.element is not None:
                    await view.fill_file_input(parsed.ref, start.element, payloads)
                elif start.chooser is not None:
                    await view.upload(start.chooser, payloads)
            except BrowserDriverError as error:
                return ToolResult(f"The browser could not give the page the files: {error}.", True)
            except PlaywrightError as error:
                reason = log_browser_failure("browser_upload", error)
                return ToolResult(
                    f"The browser could not give the page the files: {reason}."
                    f"{closed_hint(reason)}",
                    True,
                )
        return ToolResult(_uploaded(payloads, parsed.ref), False)
