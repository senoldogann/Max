"""Browser file tools on the run's own tab: upload files, take a screenshot (tasks 257, 327).

Downloads need no tool: a download a run's tab starts lands in the run's
folder and is reported in the next result (see ``maxd.browser.driver.files``).
An upload answers the page's file chooser, or fills a file input by its ref.
Files in the run's downloads or the owner's ``~/Downloads`` go as web
browsing; hidden files, Max's own data and links out of those folders are
refused; any other file is a send the owner approves, one per call (see
``maxd.agent.tools.upload_plan``). A screenshot is a look: the whole tab, or
one element of the latest view cropped by its ref.
"""

from pathlib import Path
from typing import Annotated, cast

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_failures import closed_hint, log_browser_failure
from maxd.agent.tools.browser_read import changed, gated_read
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolImage, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.upload_plan import (
    NamedFile,
    UploadPlan,
    UploadRoots,
    name_files,
    sort_upload,
)
from maxd.browser.driver import BrowserDriverError, ElementRef
from maxd.browser.driver.files_logic import format_size
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView

_MOVED = "A file changed on disk while Max was asking; call browser_upload again."
_NO_CHOOSER = (
    "No file chooser is open. Click the page's upload control with browser_act first; "
    "the result says when the page opened a file chooser."
)


_NOT_ISSUED = "Look again and use an element from the latest browser view."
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


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _target(url: str, plan: UploadPlan, element: ElementRef | None) -> ToolTarget:
    """The gate's view of an upload: a send for any file outside the two downloads folders."""
    role = "file chooser" if element is None else element.role
    if plan.other_files:
        return ToolTarget(url, "upload", role, str(plan.other_files[0]))
    names = ", ".join(path.name for path in plan.browsing_files)
    return ToolTarget(url, "upload_run_file", role, names)


def _resolved(named: tuple[Path, ...]) -> list[NamedFile] | str:
    """Where each named file is on disk; each must be a regular file that exists."""
    files: list[NamedFile] = []
    for path in named:
        try:
            real = path.resolve(strict=True)
        except (FileNotFoundError, NotADirectoryError):
            return f"There is no file at {path}."
        except (OSError, RuntimeError):
            # No permission, or a link loop: nothing Max can give the page.
            return f"Max cannot read the file at {path}."
        if not real.is_file():
            return f"There is no file at {path}."
        files.append(NamedFile(path, real))
    return files


def _uploaded(files: list[Path], element: str | None) -> str:
    named = ", ".join(f'"{path.name}" ({format_size(path.stat().st_size)})' for path in files)
    into = "the page's file chooser" if element is None else f"the file input {element}"
    return f"Max gave {into}: {named}. Look at the page to see what it did with the files."


class BrowserFileTools:
    def __init__(self, browser: BrowserService, gate: Gate, home: Path, data_dir: Path) -> None:
        self._browser = browser
        self._gate = gate
        self._home = home
        self._data_dir = data_dir

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "browser_upload",
                        "Give files to the page. With a ref, fill that file input directly; "
                        "without one, answer the file chooser the page opened (click its "
                        "upload control with browser_act first). Name files the run "
                        "downloaded by their bare names; files there and in ~/Downloads go "
                        "without asking. Any other file needs its absolute path, goes on "
                        "its own, and the owner approves it as a send. Hidden files and "
                        "Max's own data are refused.",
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

    def _plan(self, entries: list[str], downloads: Path) -> UploadPlan | str:
        named = name_files(entries, downloads, self._home)
        if isinstance(named, str):
            return named
        files = _resolved(named)
        if isinstance(files, str):
            return files
        roots = UploadRoots(
            run_downloads=downloads.resolve(),
            owner_downloads=(self._home / "Downloads").resolve(),
            data_dir=self._data_dir.resolve(),
        )
        return sort_upload(files, roots)

    async def upload(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            parsed = _Upload.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give browser_upload between one and ten files.", True)
        view = self._browser.view(run.run_id)
        async with self._browser.actions(run.run_id):
            epoch = view.epoch
            chooser = view.chooser()
            downloads = view.downloads_dir()
            url = view.issued_url()
            element = None if parsed.ref is None else view.issued_ref(parsed.ref)
        if parsed.ref is not None and element is None:
            return ToolResult(_NOT_ISSUED, True)
        if parsed.ref is None and chooser is None:
            return ToolResult(_NO_CHOOSER, True)
        plan = self._plan(parsed.files, downloads)
        if isinstance(plan, str):
            return ToolResult(plan, True)
        page_url = chooser.page.url if chooser is not None and element is None else url
        decision = await self._gate.check(run, "browser_upload", _target(page_url, plan, element))
        async with self._browser.actions(run.run_id):
            if view.epoch != epoch or (element is None and view.chooser() is not chooser):
                return changed()
            if denied := decision.refusal("Max did not allow this upload."):
                return ToolResult(denied, True)
            # The files are judged again: one may have moved or become a link meanwhile.
            again = self._plan(parsed.files, downloads)
            if again != plan:
                return ToolResult(again if isinstance(again, str) else _MOVED, True)
            files = [*plan.browsing_files, *plan.other_files]
            try:
                if parsed.ref is not None and element is not None:
                    await view.fill_file_input(parsed.ref, element, files)
                elif chooser is not None:
                    await view.upload(chooser, files)
            except BrowserDriverError as error:
                return ToolResult(f"The browser could not give the page the files: {error}.", True)
            except PlaywrightError as error:
                reason = log_browser_failure("browser_upload", error)
                return ToolResult(
                    f"The browser could not give the page the files: {reason}."
                    f"{closed_hint(reason)}",
                    True,
                )
        return ToolResult(_uploaded(files, parsed.ref), False)
