"""Navigation tools for the run's own tabs: history, links, viewport, tabs, text waits (task 615).

Each goes through the gate the existing browser tools use. Whatever opens
an address (going back or forward, opening a tab) is judged as
``browser_navigate`` judges its URL: the same address rules first (http or
https, no credentials, never maxd's own pages), then the gate on that exact
address, as ``navigate``, so a page on the owner's network asks as System
settings. Going back or forward is judged on the history entry it will
open, and refused as changed when the entry moved on meanwhile. Reading
(links, a resized page, the page after a wait, the tab list) is a gated look
at the current page. Switching tabs is a look at the tab switched to, and
closing one is judged on its address. A run only ever names its own tabs.
"""

from collections.abc import Awaitable, Callable
from typing import Literal

from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import browser_spec, text_result, valid_page_url
from maxd.agent.tools.browser_read import ENGINE_PAGE, changed, gated_read
from maxd.agent.tools.gate import Gate, ToolTarget, refusal_off_loop
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.browser.driver import BrowserDriverError
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.failures import closed_hint, log_browser_failure
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView, ViewToken
from maxd.local_network import is_engine_url, served_locally

_BAD_URL = "Only HTTP and HTTPS URLs without embedded credentials are allowed."


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _History(_NoArguments):
    forward: bool = False


class _Links(_NoArguments):
    limit: int = Field(default=100, ge=1, le=200)


class _Viewport(_NoArguments):
    width: int = Field(ge=320, le=3840)
    height: int = Field(ge=320, le=2160)


class _Tabs(_NoArguments):
    action: Literal["list", "open", "switch", "close"] = "list"
    url: str = Field(default="", max_length=4096)
    tab: int = Field(default=0, ge=0, le=99)


class _WaitText(_NoArguments):
    text: str = Field(min_length=1, max_length=200)
    timeout_s: float = Field(default=10.0, ge=1.0, le=30.0)


type _Read = Callable[[BrowserView, ApprovedRead], Awaitable[str]]


class BrowserNavigationTools:
    """History, links, viewport, tabs and text waits, each on the calling run's own tabs."""

    def __init__(self, browser: BrowserService, gate: Gate) -> None:
        self._browser = browser
        self._gate = gate

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    browser_spec(
                        "browser_history",
                        "Go back one page in the run's tab, or forward with forward=true, "
                        "and read it.",
                        _History,
                    ),
                    self.history,
                ),
                (
                    browser_spec(
                        "browser_links",
                        "List the page's links (ref, text, absolute URL) minus aria-hidden, "
                        "boxless or unreachable ones; styling may hide others. Scroll to "
                        "[off view] links before clicking.",
                        _Links,
                    ),
                    self.links,
                ),
                (
                    browser_spec(
                        "browser_viewport",
                        "Resize the run's tab's viewport in CSS pixels, then read the page.",
                        _Viewport,
                    ),
                    self.viewport,
                ),
                (
                    browser_spec(
                        "browser_tabs",
                        "The run's own tabs: list them, open a URL in a new one, or switch to "
                        "or close one by its number.",
                        _Tabs,
                    ),
                    self.tabs,
                ),
                (
                    browser_spec(
                        "browser_wait_text",
                        "Wait until the text shows on the current page, then read the page.",
                        _WaitText,
                    ),
                    self.wait_text,
                ),
            )
        )

    def _read(self, run: RunContext, tool: str, read: _Read) -> Awaitable[ToolResult]:
        async def result(view: BrowserView, approved: ApprovedRead) -> ToolResult:
            return text_result(await read(view, approved))

        return gated_read(
            self._browser, self._gate, run, tool, "Max did not allow this read.", result
        )

    async def _gated(
        self,
        run: RunContext,
        tool: str,
        target: ToolTarget,
        previous: ViewToken,
        go: Callable[[BrowserView], Awaitable[str]],
    ) -> ToolResult:
        """Judge ``target``, then run ``go`` while the run's view is still the one judged."""
        decision = await self._gate.check(run, tool, target)
        async with self._browser.actions(run.run_id):
            view = self._browser.view(run.run_id, run.activity.redact)
            if view.changed_since(previous):
                return changed()
            try:
                if denied := await refusal_off_loop(decision, "Max did not allow this."):
                    return ToolResult(denied, True)
                await self._browser.session()
                if denied := await refusal_off_loop(decision, "Max did not allow this."):
                    return ToolResult(denied, True)
                return text_result(await go(view))
            except PlaywrightError as error:
                reason = log_browser_failure(tool, error)
                return ToolResult(
                    f"The browser could not do this: {reason}.{closed_hint(reason)}", True
                )
            except BrowserDriverError as error:
                return ToolResult(str(error), True)

    def _opens(self, url: str) -> ToolResult | None:
        """The refusal for an address no browser tool opens, before any gate."""
        if not valid_page_url(url):
            return ToolResult(_BAD_URL, True)
        if is_engine_url(url, self._browser.engine_ports):
            return ToolResult(ENGINE_PAGE, True)
        return None

    async def history(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            forward = _History.model_validate(arguments).forward
        except ValidationError:
            return ToolResult("browser_history takes only forward (true or false).", True)
        step = 1 if forward else -1
        async with self._browser.actions(run.run_id):
            view = self._browser.view(run.run_id, run.activity.redact)
            previous = view.token()
            url = await view.history_entry(step)
        if url is None or not valid_page_url(url):
            # The tab's first entry is its blank start, which is no web page.
            later = "later" if forward else "earlier"
            return ToolResult(f"There is no {later} web page in this tab.", True)
        if is_engine_url(url, self._browser.engine_ports):
            return ToolResult(ENGINE_PAGE, True)
        return await self._gated(
            run,
            "browser_history",
            ToolTarget(url, "navigate"),
            previous,
            lambda view: view.history(step, url),
        )

    async def links(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            limit = _Links.model_validate(arguments).limit
        except ValidationError:
            return ToolResult("Give browser_links a limit from 1 to 200.", True)
        return await self._read(
            run, "browser_links", lambda view, approved: view.links(limit, approved)
        )

    async def viewport(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            size = _Viewport.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give browser_viewport a width from 320 to 3840 and a height from 320 to 2160.",
                True,
            )
        return await self._read(
            run,
            "browser_viewport",
            lambda view, approved: view.resize(size.width, size.height, approved),
        )

    async def wait_text(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            asked = _WaitText.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give browser_wait_text the text and a timeout from 1 to 30 seconds.", True
            )
        return await self._read(
            run,
            "browser_wait_text",
            lambda view, approved: view.wait_text(asked.text, asked.timeout_s, approved),
        )

    async def tabs(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            asked = _Tabs.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give browser_tabs an action (list, open, switch, close), a url to open, "
                "or a tab number.",
                True,
            )
        match asked.action:
            case "list":
                return await self._read(
                    run, "browser_tabs", lambda view, approved: view.tab_list(approved)
                )
            case "open":
                if not asked.url:
                    return ToolResult("Give browser_tabs the url to open.", True)
                return await self._open(run, asked.url)
            case "switch" | "close":
                if asked.tab == 0:
                    return ToolResult("Give browser_tabs the tab number from its list.", True)
                return await self._on_tab(run, asked.action, asked.tab)

    async def _open(self, run: RunContext, url: str) -> ToolResult:
        if refused := self._opens(url):
            return refused
        async with self._browser.actions(run.run_id):
            previous = self._browser.view(run.run_id, run.activity.redact).token()
        return await self._gated(
            run,
            "browser_tabs",
            ToolTarget(url, "navigate"),
            previous,
            lambda view: view.open_tab(url),
        )

    async def _on_tab(
        self, run: RunContext, action: Literal["switch", "close"], number: int
    ) -> ToolResult:
        async with self._browser.actions(run.run_id):
            view = self._browser.view(run.run_id, run.activity.redact)
            previous = view.token()
            address = await view.tab_address(number)
        if address is None:
            return ToolResult(f"This run has no tab {number}; list its tabs.", True)
        url, served = address
        if is_engine_url(url, self._browser.engine_ports):
            return ToolResult(ENGINE_PAGE, True)
        if action == "close":
            return await self._gated(
                run,
                "browser_tabs",
                ToolTarget(url, "close tab"),
                previous,
                lambda view: view.close_tab(number, url),
            )
        # A tab whose server Max never saw counts as local (review-523-r1).
        local = served_locally(url, served)
        approved = ApprovedRead(url, local)
        return await self._gated(
            run,
            "browser_tabs",
            ToolTarget(url, "look", local_network=local),
            previous,
            lambda view: view.switch_tab(number, approved),
        )
