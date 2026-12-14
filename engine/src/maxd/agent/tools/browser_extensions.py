"""The tools that load, list and remove unpacked Chrome extensions (task 560).

Ported from Dot's ``src/dotagent/tools/browser_extensions.py`` at
``c72dfdb3e``, adapted to Max's gate. A loaded extension is code that sees
every page and every sign-in of Max's Chrome, and Max loads it again at each
start, so loading asks twice: the ``install`` card, then the ``persistence``
card. Without the second approval the extension stays loaded for this run only
and is gone at the next start. Both cards are asked in every mode, Full Auto
included: a folder that reaches the browser cannot be taken back. Removing an
extension asks like any other browser action; its rows are one kind
(``browsed_web``), because the activity feed's set is closed.

Dot's ``payment_guard.py`` has no counterpart here: Max has no page-script tool
such as ``browser_eval``, so a page's own click never reaches Max's code, and
task 560 leaves it out of scope. In owner mode (task 554) the tools refuse:
extensions load only in Max's own Chrome, never the owner's.
"""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver.extension_rules import (
    EXTENSION_ID_PATTERN,
    ExtensionRefusedError,
    LoadedExtension,
    manifest_refusal,
)
from maxd.browser.driver.extensions import ExtensionLoader
from maxd.browser.driver.types import BrowserDriverError
from maxd.browser.modes import MODE_OWNER, BrowserMode
from maxd.browser.service import BrowserService

LOAD_TOOL = "browser_extension_load"
LIST_TOOL = "browser_extension_list"
REMOVE_TOOL = "browser_extension_remove"

_INSTALL_REFUSED = "Max did not allow loading this extension."
_OWNER_MODE_REFUSED = (
    "Extensions load only in Max's own Chrome. Max is working in the owner's "
    "Chrome; switch the browser mode to Max's Chrome to load, list or remove "
    "extensions."
)
_REMOVE_REFUSED = "Max did not allow removing this extension."
_PATH = Field(
    min_length=1,
    max_length=4096,
    description="Absolute path of the folder holding manifest.json.",
)


class _NoArguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Load(_NoArguments):
    path: Annotated[str, _PATH]


class _Remove(_NoArguments):
    extension_id: Annotated[str, Field(pattern=EXTENSION_ID_PATTERN)]


class _List(_NoArguments):
    pass


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _target(folder: Path, action: str) -> ToolTarget:
    """The gate's view of an extension action: the folder, named by its last
    part, and the action's own word (install, persistence, remove)."""
    return ToolTarget(str(folder), action, role="extension", name=folder.name)


def _describe(loaded: LoadedExtension) -> str:
    """One line of an extension: its name and version as its manifest gives
    them, its id, and where the owner's folder was."""
    return f"{loaded.name} {loaded.version} (id {loaded.id}), from {loaded.source}"


def _listed(record: LoadedExtension) -> str:
    return f"- {_describe(record)}; Chrome loads the copy {record.folder}"


class BrowserExtensionTools:
    """The three extension tools, gated like every other browser tool."""

    def __init__(
        self,
        extensions: ExtensionLoader,
        gate: Gate,
        mode: Callable[[], BrowserMode] | None = None,
    ) -> None:
        self._extensions = extensions
        self._gate = gate
        self._mode = mode

    @classmethod
    def on_this_mac(cls, browser: BrowserService, gate: Gate) -> "BrowserExtensionTools":
        return cls(browser.extensions, gate, lambda: browser.mode)

    def _owner_refusal(self) -> ToolResult | None:
        """The owner-mode refusal, before any gate card (task 554)."""
        if self._mode is not None and self._mode() == MODE_OWNER:
            return ToolResult(_OWNER_MODE_REFUSED, True)
        return None

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "browser_extension_load",
                        "Load an unpacked Chrome extension folder into Max's browser. The "
                        "owner approves the install, then whether it reloads at each start; "
                        "without that second approval it is gone at the next start.",
                        _Load,
                    ),
                    self.load,
                ),
                (
                    _spec(
                        "browser_extension_list",
                        "List unpacked extensions loaded in Max's browser, with the ids "
                        "browser_extension_remove takes.",
                        _List,
                    ),
                    self.listed,
                ),
                (
                    _spec(
                        "browser_extension_remove",
                        "Remove an extension browser_extension_load loaded; it stays active "
                        "until the browser restarts and is not reloaded.",
                        _Remove,
                    ),
                    self.remove,
                ),
            )
        )

    async def load(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            parsed = _Load.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "browser_extension_load takes the path of the extension's folder.", True
            )
        if refusal := self._owner_refusal():
            return refusal
        folder = Path(parsed.path).expanduser()
        try:
            await asyncio.to_thread(manifest_refusal, folder)
        except ExtensionRefusedError as error:
            return ToolResult(str(error), True)
        decision = await self._gate.check(run, LOAD_TOOL, _target(folder, "install"))
        if denied := decision.refusal(_INSTALL_REFUSED):
            return ToolResult(denied, True)
        try:
            loaded = await self._extensions.load(folder)
        except ExtensionRefusedError as error:
            return ToolResult(str(error), True)
        except BrowserDriverError as error:
            return ToolResult(f"Chrome did not load the extension: {error}.", True)
        keep = await self._gate.check(run, LOAD_TOOL, _target(folder, "persistence"))
        if keep.refusal(_INSTALL_REFUSED) is not None:
            return ToolResult(
                f"Loaded {_describe(loaded)} into Max's browser for this run only. It is gone "
                "at the next start of the browser, because the owner did not approve loading "
                "it again at each start.",
                False,
            )
        await self._extensions.remember(loaded)
        return ToolResult(
            f"Loaded {_describe(loaded)} into Max's browser. It runs in every tab from now on, "
            "and Max loads it again each time its browser starts, until browser_extension_remove "
            "removes it. Chrome runs a copy of the folder: after changing the folder, load it "
            "again.",
            False,
        )

    async def listed(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        if refusal := self._owner_refusal():
            return refusal
        decision = await self._gate.check(run, LIST_TOOL, ToolTarget("about:blank", "look"))
        if denied := decision.refusal("Max did not allow listing the extensions."):
            return ToolResult(denied, True)
        try:
            records = await self._extensions.records()
        except ExtensionRefusedError as error:
            return ToolResult(str(error), True)
        if not records:
            return ToolResult("No extension is loaded into Max's browser.", False)
        lines = "\n".join(_listed(record) for record in records)
        return ToolResult(
            "Extensions loaded into Max's browser, loaded again at each of its starts:\n" + lines,
            False,
        )

    async def remove(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            parsed = _Remove.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "browser_extension_remove takes the id browser_extension_list shows.", True
            )
        if refusal := self._owner_refusal():
            return refusal
        decision = await self._gate.check(
            run, REMOVE_TOOL, ToolTarget(parsed.extension_id, "remove", role="extension")
        )
        if denied := decision.refusal(_REMOVE_REFUSED):
            return ToolResult(denied, True)
        try:
            removed = await self._extensions.remove(parsed.extension_id)
        except ExtensionRefusedError as error:
            return ToolResult(str(error), True)
        return ToolResult(
            f"Removed {_describe(removed)} from Max's browser. It stays loaded until the "
            "browser's next start, and Max does not load it again.",
            False,
        )
