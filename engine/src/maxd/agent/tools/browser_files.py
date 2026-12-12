"""Browser file tools on the run's own tab: answer a file chooser, take a screenshot (task 257).

Downloads need no tool: a download a run's tab starts lands in the run's
folder and is reported in the next result (see ``maxd.browser.driver.files``).
An upload goes through the gate: files the run downloaded itself are web
browsing, any other file is a send the owner approves, one per call.
"""

import logging
from pathlib import Path
from typing import Annotated, cast

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_failures import closed_hint, log_browser_failure
from maxd.agent.tools.browser_read import changed, gated_read
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolImage, ToolRegistry, ToolResult, ToolSpec
from maxd.agent.tools.upload_plan import UploadPlan, plan_upload
from maxd.browser.driver import BrowserDriverError
from maxd.browser.driver.files_logic import format_size
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView

_LOG = logging.getLogger(__name__)

_NO_CHOOSER = (
    "No file chooser is open. Click the page's upload control with browser_act first; "
    "the result says when the page opened a file chooser."
)


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Upload(_NoArguments):
    files: list[Annotated[str, Field(min_length=1, max_length=4096)]] = Field(
        min_length=1, max_length=10
    )


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _target(url: str, plan: UploadPlan) -> ToolTarget:
    """The gate's view of an upload: a send for any file the run did not download."""
    if plan.other_files:
        return ToolTarget(url, "upload", "file chooser", str(plan.other_files[0]))
    names = ", ".join(path.name for path in plan.run_files)
    return ToolTarget(url, "upload_run_file", "file chooser", names)


def _existing(plan: UploadPlan, downloads: Path) -> list[Path] | str:
    """The files to give the page, each checked to exist (and to stay in the run's folder)."""
    folder = downloads.resolve()
    files: list[Path] = []
    for path in plan.run_files:
        resolved = path.resolve()
        if not resolved.is_relative_to(folder) or not resolved.is_file():
            return f'There is no file named "{path.name}" in this run\'s downloads folder.'
        files.append(resolved)
    for path in plan.other_files:
        if not path.is_file():
            return f"There is no file at {path}."
        files.append(path)
    return files


def _uploaded(files: list[Path]) -> str:
    named = ", ".join(f'"{path.name}" ({format_size(path.stat().st_size)})' for path in files)
    return (
        f"Max gave the page's file chooser: {named}. "
        "Look at the page to see what it did with the files."
    )


class BrowserFileTools:
    def __init__(self, browser: BrowserService, gate: Gate, home: Path) -> None:
        self._browser = browser
        self._gate = gate
        self._home = home

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "browser_upload",
                        "Answer the file chooser the page opened (click its upload control "
                        "with browser_act first). Name files the run downloaded by their bare "
                        "names in this run's downloads folder; they go without asking. Any "
                        "other file needs its absolute path, goes on its own, and the owner "
                        "approves it as a send.",
                        _Upload,
                    ),
                    self.upload,
                ),
                (
                    _spec(
                        "browser_screenshot",
                        "Take a PNG of the run's tab as it looks now, to show the owner or to "
                        "see a chart, canvas or image the page text does not describe. It "
                        "gives no refs: read and act on pages with browser_look.",
                        _NoArguments,
                    ),
                    self.screenshot,
                ),
            )
        )

    async def screenshot(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            _NoArguments.model_validate(arguments)
        except ValidationError:
            return ToolResult("browser_screenshot takes no arguments.", True)

        async def take(view: BrowserView) -> ToolResult:
            if not run.activity.has_secrets():
                shot = await view.screenshot()
            else:
                # A run that registered a secret masks every password
                # and filled secret field; if the mask cannot be built
                # the screenshot is refused rather than taken unmasked.
                try:
                    session = await self._browser.session()
                    snapshot = await session.snapshot(run.run_id)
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
                    shot = await view.screenshot(mask_refs=snapshot.secret_refs)
                except (BrowserDriverError, PlaywrightError) as error:
                    _LOG.warning(
                        "screenshot_mask_failed",
                        extra={"run_id": run.run_id, "error": type(error).__name__},
                    )
                    return ToolResult(
                        "Max did not allow this screenshot: the secret fields could not be masked.",
                        True,
                    )
            text = f"A PNG of the run's tab, saved in this run's folder as {shot.path.name}."
            return ToolResult(text, False, (ToolImage(shot.png, "image/png"),))

        return await gated_read(
            self._browser,
            self._gate,
            run,
            "browser_screenshot",
            "Max did not allow this screenshot.",
            take,
        )

    async def upload(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            entries = _Upload.model_validate(arguments).files
        except ValidationError:
            return ToolResult("Give browser_upload between one and ten files.", True)
        view = self._browser.view(run.run_id)
        async with self._browser.actions(run.run_id):
            epoch = view.epoch
            chooser = view.chooser()
            downloads = view.downloads_dir()
        if chooser is None:
            return ToolResult(_NO_CHOOSER, True)
        plan = plan_upload(entries, downloads, self._home)
        if isinstance(plan, str):
            return ToolResult(plan, True)
        decision = await self._gate.check(run, "browser_upload", _target(chooser.page.url, plan))
        async with self._browser.actions(run.run_id):
            if view.epoch != epoch or view.chooser() is not chooser:
                return changed()
            if denied := decision.refusal("Max did not allow this upload."):
                return ToolResult(denied, True)
            files = _existing(plan, downloads)
            if isinstance(files, str):
                return ToolResult(files, True)
            try:
                await view.upload(chooser, files)
            except BrowserDriverError as error:
                return ToolResult(f"The browser could not answer the file chooser: {error}.", True)
            except PlaywrightError as error:
                reason = log_browser_failure("browser_upload", error)
                return ToolResult(
                    f"The browser could not answer the file chooser: {reason}."
                    f"{closed_hint(reason)}",
                    True,
                )
        return ToolResult(_uploaded(files), False)
