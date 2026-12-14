"""Refuse a run's input tools while the owner holds control of its live view.

Two seams share one ``OwnerControl`` board:

- ``guard_tools`` wraps the tool handlers. An input tool is refused before
  it resolves anything while the owner holds control, and a ref-based act
  is refused when its view predates the latest hand-back. A view tool that
  succeeds stamps its surface with the release count it started at.
- ``OwnerControlGate`` wraps the approval gate, so an act that waited on
  the owner's approval is checked again once the gate answers, and every
  step re-checks control right before its input through ``live``.

Refused actions are never queued: the model gets a tool error and decides.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_extensions import BrowserExtensionTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.browser_tab import BrowserTabTools
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget
from maxd.agent.tools.registry import Handler, JsonObject, ToolRegistry, ToolResult
from maxd.browser.service import BrowserService
from maxd.desktop.service import DesktopService
from maxd.live.handoff import (
    OWNER_HAS_CONTROL,
    VIEW_BEFORE_RELEASE,
    OwnerControl,
    RunControl,
    Surface,
    owner_refusal,
    stale_view_refusal,
)
from maxd.tool_steps import note_step_refusal

#: Tools that send input to a page or an app: refused while the owner holds control.
INPUT_TOOLS = frozenset(
    {
        "browser_navigate",
        "browser_act",
        "browser_check",
        "browser_upload",
        "browser_extension_load",
        "browser_extension_remove",
        "desktop_act",
    }
)

#: Input tools whose targets come from a view, so the view must postdate the last release.
#: An upload answers the run's pending file chooser, which the owner may have opened
#: (or replaced) while holding control, so the agent looks again before answering it.
VIEW_ACTS: Mapping[str, Surface] = {
    "browser_act": Surface.BROWSER,
    "browser_upload": Surface.BROWSER,
    "desktop_act": Surface.DESKTOP,
}

#: Tools whose successful result is a new view of their surface.
VIEWS: Mapping[str, Surface] = {
    "browser_navigate": Surface.BROWSER,
    "browser_look": Surface.BROWSER,
    "browser_find": Surface.BROWSER,
    "browser_act": Surface.BROWSER,
    "browser_screenshot": Surface.BROWSER,
    "desktop_look": Surface.DESKTOP,
    "desktop_act": Surface.DESKTOP,
}

_CHANGED_DURING = (
    "Note: the owner took control of this run's live view while this action ran. "
    "Look again before the next action; if the owner still has control, wait or ask the owner."
)


def tool_refusal(control: RunControl, tool: str) -> str | None:
    """The tool error for calling ``tool`` under ``control``, or ``None`` when it may run."""
    if tool not in INPUT_TOOLS:
        return None
    if refused := owner_refusal(control):
        return refused
    surface = VIEW_ACTS.get(tool)
    return stale_view_refusal(control, surface) if surface is not None else None


def control_note(text: str, before: RunControl, after: RunControl, tool: str) -> str | None:
    """A note for an input tool's result when the owner took control while it ran.

    A result that is already one of these refusals needs no note.
    """
    if tool not in INPUT_TOOLS or (not after.owners and after.releases == before.releases):
        return None
    if text.startswith((f"error [{OWNER_HAS_CONTROL}]", f"error [{VIEW_BEFORE_RELEASE}]")):
        return None
    return _CHANGED_DURING


def _guarded(name: str, handler: Handler, control: OwnerControl) -> Handler:
    async def guarded(run: RunContext, arguments: JsonObject) -> ToolResult:
        before = control.get(run.run_id)
        if refused := tool_refusal(before, name):
            note_step_refusal("owner_control")
            return ToolResult(refused, True)
        result = await handler(run, arguments)
        surface = VIEWS.get(name)
        if surface is not None and not result.is_error:
            control.viewed(run.run_id, surface, before.releases)
        note = control_note(result.text, before, control.get(run.run_id), name)
        if note is None:
            return result
        return replace(result, text=f"{result.text}\n{note}")

    return guarded


def guard_tools(registry: ToolRegistry, control: OwnerControl) -> ToolRegistry:
    """``registry`` with every input tool refused while the owner holds control."""
    return registry.wrapped(lambda name, handler: _guarded(name, handler, control))


def _both(first: Callable[[], bool] | None, second: Callable[[], bool]) -> Callable[[], bool]:
    if first is None:
        return second
    return lambda: first() and second()


class OwnerControlGate:
    """A gate that also refuses input tools while the owner holds control."""

    def __init__(self, gate: Gate, control: OwnerControl) -> None:
        self._gate = gate
        self._control = control

    def _refusal(self, run: RunContext, tool: str) -> str | None:
        return tool_refusal(self._control.get(run.run_id), tool)

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        # Before the gate, so the owner is not asked about an action that cannot run.
        if refused := self._refusal(run, tool):
            note_step_refusal("owner_control")
            return GateDecision(False, refused)
        decision = await self._gate.check(run, tool, target)
        if tool not in INPUT_TOOLS or not decision.allowed:
            return decision
        # The owner may have taken control while the gate waited on an approval.
        if refused := self._refusal(run, tool):
            note_step_refusal("owner_control")
            return GateDecision(False, refused)
        return replace(
            decision, live=_both(decision.live, lambda: self._refusal(run, tool) is None)
        )

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return self._gate.asks_for_risk(run, tool, target)


def controlled_tools(
    browser: BrowserService, desktop: DesktopService, gate: Gate, *, home: Path, data_dir: Path
) -> ToolRegistry:
    """The browser, browser file and desktop tools, refused while the owner holds a run's control.

    The board is the browser service's, which the live route shares. ``home`` is
    where an upload's absolute paths may come from; ``data_dir`` is Max's own
    data, which no upload reads.
    """
    control = browser.owner_control
    controlled = OwnerControlGate(gate, control)
    tools = (
        BrowserTools(browser, controlled)
        .registry()
        .combined(BrowserTabTools(browser, controlled).registry())
        .combined(BrowserFileTools.on_this_mac(browser, controlled, home, data_dir).registry())
        .combined(BrowserExtensionTools.on_this_mac(browser, controlled).registry())
        .combined(DesktopTools(desktop, controlled).registry())
    )
    return guard_tools(tools, control)
