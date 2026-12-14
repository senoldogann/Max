"""Three read-only readers of the run's tab: its console, its calls, and CSS records.

Ported from Dot's ``browser/console.py``, ``browser/network.py`` and
``browser/extract.py`` at commit ``c72dfdb3e``. Each reads through
``gated_read``, so it meets the same gate as ``browser_look``: the page's
address, whether it was served locally, and the same refusal. None of them
sends input, runs script of the model's own, or adds a round trip to the page
except the extract, which asks the page for the records it was specced.
"""

from collections.abc import Awaitable, Callable
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser_read import gated_read
from maxd.agent.tools.gate import Gate
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver.read import ApprovedRead
from maxd.browser.service import BrowserService
from maxd.browser.view import BrowserView

_READ_REFUSAL = "Max did not allow this read."
#: The longest needle a call list is filtered by, and the largest list shown.
_MAX_NEEDLE = 200
_MAX_LIMIT = 100


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Console(_NoArguments):
    level: Literal["error", "warning", "info", "log", "debug"] | None = None
    limit: int = Field(default=40, ge=1, le=_MAX_LIMIT)


class _Network(_NoArguments):
    needle: str = Field(default="", max_length=_MAX_NEEDLE)
    number: int | None = Field(default=None, ge=0)
    limit: int = Field(default=20, ge=1, le=_MAX_LIMIT)


class _Extract(_NoArguments):
    records: str = Field(default="", max_length=200)
    fields: dict[str, str] = Field(min_length=1, max_length=20)
    limit: int = Field(default=20, ge=1, le=50)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _text_read(
    read: Callable[[BrowserView, ApprovedRead], Awaitable[str]],
) -> Callable[[BrowserView, ApprovedRead], Awaitable[ToolResult]]:
    """A gated read whose text is the whole result; a page's own words are no error."""

    async def result(view: BrowserView, approved: ApprovedRead) -> ToolResult:
        text = await read(view, approved)
        return ToolResult(text, text.startswith("error ["))

    return result


class BrowserTabTools:
    """The console, call and CSS-record readers of one run's tab."""

    def __init__(self, browser: BrowserService, gate: Gate) -> None:
        self._browser = browser
        self._gate = gate

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "browser_console",
                        "Read the console lines and uncaught errors of the current "
                        "page, newest first. Use it when a page does not work and you "
                        "need the site's own errors.",
                        _Console,
                    ),
                    self.console,
                ),
                (
                    _spec(
                        "browser_network",
                        "Read the XHR and fetch calls the current page made, newest "
                        "first, each with a number; give that number to read the one "
                        "answer your list, search or feed is drawn from.",
                        _Network,
                    ),
                    self.network,
                ),
                (
                    _spec(
                        "browser_extract",
                        "Read records out of the current page by a CSS spec: 'records' "
                        "picks the rows (empty for the whole page) and 'fields' maps "
                        "each name to a CSS selector, or 'selector@attribute'. A "
                        "password, one-time-code or card field is never read.",
                        _Extract,
                    ),
                    self.extract,
                ),
            )
        )

    async def console(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            asked = _Console.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give browser_console a level (error, warning, info, log, debug) and a limit.",
                True,
            )
        return await gated_read(
            self._browser,
            self._gate,
            run,
            "browser_console",
            _READ_REFUSAL,
            _text_read(lambda view, _approved: view.console(asked.level, asked.limit)),
        )

    async def network(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            asked = _Network.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give browser_network a needle, a number from an earlier list, or a limit.", True
            )
        if asked.number is not None and asked.needle:
            return ToolResult(
                "Give browser_network either a number to read one answer or a needle "
                "to list calls, not both.",
                True,
            )
        number = asked.number

        async def read(view: BrowserView, _approved: ApprovedRead) -> str:
            if number is not None:
                return await view.network_answer(number)
            return await view.network(asked.needle, asked.limit)

        return await gated_read(
            self._browser, self._gate, run, "browser_network", _READ_REFUSAL, _text_read(read)
        )

    async def extract(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            asked = _Extract.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give browser_extract at least one field as 'name': 'css selector' "
                "(an attribute as 'selector@attribute'), and a limit.",
                True,
            )
        return await gated_read(
            self._browser,
            self._gate,
            run,
            "browser_extract",
            _READ_REFUSAL,
            _text_read(
                lambda view, approved: view.extract(
                    asked.records, asked.fields, asked.limit, approved
                )
            ),
        )
