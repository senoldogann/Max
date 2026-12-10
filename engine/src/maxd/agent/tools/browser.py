"""Browser tools with one shared view and a gate before browser actions."""

import logging
from typing import cast
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import Step
from maxd.browser.service import BrowserService

_LOG = logging.getLogger(__name__)


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Navigate(_NoArguments):
    url: str = Field(min_length=1, max_length=4096)


class _Act(_NoArguments):
    steps: list[Step] = Field(min_length=1, max_length=10)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _validate_url(url: str) -> bool:
    if "\\" in url or any(ord(char) < 33 for char in url):
        return False
    try:
        split = urlsplit(url)
        _ = split.port
        return (
            split.scheme in {"http", "https"}
            and bool(split.hostname)
            and split.username is None
            and split.password is None
        )
    except ValueError:
        return False


def _result(text: str) -> ToolResult:
    initial = text.split("\n<", 1)[0]
    return ToolResult(text, text.startswith("error [") or ": error [" in initial)


def _log_browser_failure(tool: str, error: PlaywrightError) -> None:
    # Playwright's raw exception can include a typed value or a URL query. Preserve
    # the traceback frames and a safe cause without copying those values into logs.
    raw = str(error).casefold()
    if "executable doesn't exist" in raw or "executable not found" in raw:
        reason = "Chromium executable unavailable"
    elif "timeout" in raw or "timed out" in raw:
        reason = "browser operation timed out"
    elif "has been closed" in raw or "browser closed" in raw:
        reason = "browser closed before the operation finished"
    else:
        reason = type(error).__name__
    safe_error = PlaywrightError(reason)
    _LOG.warning(
        "browser_tool_failed",
        extra={"tool": tool, "error": reason},
        exc_info=(PlaywrightError, safe_error, error.__traceback__),
    )


class BrowserTools:
    def __init__(self, browser: BrowserService, gate: Gate) -> None:
        self._browser = browser
        self._gate = gate

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec("browser_navigate", "Open a web page and read it.", _Navigate),
                    self.navigate,
                ),
                (_spec("browser_look", "Read the current web page.", _NoArguments), self.look),
                (
                    _spec("browser_act", "Batch up to ten steps on the current page.", _Act),
                    self.act,
                ),
            )
        )

    async def _authorize(self, run: RunContext, tool: str, target: ToolTarget) -> ToolResult | None:
        decision = await self._gate.check(run, tool, target)
        if decision.allowed:
            return None
        return ToolResult(decision.reason or "Max did not allow this action.", True)

    async def navigate(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            url = _Navigate.model_validate(arguments).url
        except ValidationError:
            return ToolResult("Give browser_navigate a valid URL.", True)
        if not _validate_url(url):
            return ToolResult(
                "Only HTTP and HTTPS URLs without embedded credentials are allowed.", True
            )
        async with self._browser.actions:
            if denied := await self._authorize(
                run, "browser_navigate", ToolTarget(url, "navigate")
            ):
                return denied
            try:
                await self._browser.session()
                return _result(await self._browser.view().navigate(url))
            except PlaywrightError as error:
                _log_browser_failure("browser_navigate", error)
                return ToolResult("The browser could not open this page.", True)

    async def look(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            _NoArguments.model_validate(arguments)
        except ValidationError:
            return ToolResult("browser_look takes no arguments.", True)
        async with self._browser.actions:
            view = self._browser.view()
            if denied := await self._authorize(
                run, "browser_look", ToolTarget(view.issued_url(), "look")
            ):
                return denied
            try:
                await self._browser.session()
                return _result(await view.look())
            except PlaywrightError as error:
                _log_browser_failure("browser_look", error)
                return ToolResult("The browser could not read this page.", True)

    async def act(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            steps = _Act.model_validate(arguments).steps
        except ValidationError:
            return ToolResult("Give browser_act between one and ten valid steps.", True)
        async with self._browser.actions:
            view = self._browser.view()
            url = view.issued_url()
            if url == "about:blank":
                return ToolResult("Open or look at a page before using browser_act.", True)
            for step in steps:
                ref = view.issued_ref(step.ref) if step.ref is not None else None
                if step.ref is not None and ref is None:
                    return ToolResult(
                        "Look again and use an element from the latest browser view.", True
                    )
                target = ToolTarget(
                    url, step.action, ref.role if ref else None, ref.name if ref else None
                )
                if denied := await self._authorize(run, "browser_act", target):
                    return denied
            try:
                return _result(await view.act(steps))
            except PlaywrightError as error:
                _log_browser_failure("browser_act", error)
                return ToolResult("The browser could not complete these steps.", True)
