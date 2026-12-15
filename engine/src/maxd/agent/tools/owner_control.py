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
from maxd.agent.tools.browser_actions import BrowserActionTools
from maxd.agent.tools.browser_extensions import BrowserExtensionTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.browser_nav import BrowserNavigationTools
from maxd.agent.tools.browser_tab import BrowserTabTools
from maxd.agent.tools.clipboard import ClipboardTools
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.desktop_apps import DesktopApps
from maxd.agent.tools.gate import Gate, GateDecision, ToolTarget
from maxd.agent.tools.registry import Handler, JsonObject, ToolRegistry, ToolResult
from maxd.agent.tools.replay_guard import REPLAY_BATCH
from maxd.agent.tools.safari import SafariTools
from maxd.browser.replay_store import RecipeStore
from maxd.browser.replay_trail import ReplayTrail
from maxd.browser.service import BrowserService
from maxd.desktop.clipboard import MacClipboard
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
from maxd.safari.desk import SafariDesk
from maxd.step_refused import StepRefusal
from maxd.tool_steps import note_step_refusal

#: Tools that send input to a page or an app: refused while the owner holds control.
INPUT_TOOLS = frozenset(
    {
        "browser_navigate",
        "browser_act",
        "browser_check",
        "browser_upload",
        "browser_create_login",
        "desktop_act",
        "desktop_clipboard_write",
        "fill_secret",
        "safari_open",
        "safari_act",
        "browser_extension_load",
        "browser_extension_remove",
        # Going back or forward and opening a tab open a page; switching or
        # closing a tab and resizing change what the owner's view shows.
        "browser_history",
        "browser_tabs",
        "browser_viewport",
    }
)

#: Input tools whose targets come from a view, so the view must postdate the last release.
#: An upload answers the run's pending file chooser, which the owner may have opened
#: (or replaced) while holding control, so the agent looks again before answering it.
VIEW_ACTS: Mapping[str, Surface] = {
    "browser_act": Surface.BROWSER,
    "browser_upload": Surface.BROWSER,
    "desktop_act": Surface.DESKTOP,
    # A fill acts on a field ref from the view, like an act step.
    "fill_secret": Surface.BROWSER,
}

#: Tools whose successful result is a new view of their surface.
VIEWS: Mapping[str, Surface] = {
    "browser_navigate": Surface.BROWSER,
    "browser_look": Surface.BROWSER,
    "browser_find": Surface.BROWSER,
    "browser_act": Surface.BROWSER,
    "browser_screenshot": Surface.BROWSER,
    "browser_history": Surface.BROWSER,
    "browser_links": Surface.BROWSER,
    "browser_viewport": Surface.BROWSER,
    "browser_wait_text": Surface.BROWSER,
    "desktop_look": Surface.DESKTOP,
    "desktop_search": Surface.DESKTOP,
    "desktop_act": Surface.DESKTOP,
}

#: Browser tools a saved action cannot replay: a sequence that used one is not saved.
_BREAKS_REPLAY = frozenset(
    {"browser_upload", "browser_check", "browser_history", "browser_tabs", "browser_viewport"}
)

_CHANGED_DURING = (
    "Note: the owner took control of this run's live view while this action ran. "
    "Look again before the next action; if the owner still has control, wait or ask the owner."
)


def owner_step_refusal(tool: str) -> StepRefusal:
    """The typed refusal an owner-control refusal records (task 387).

    Named by surface, with the tool's own permission category, so a
    desktop refusal and a browser refusal are distinct keys; no site,
    app or control text rides along.
    """
    if tool.startswith("desktop_"):
        return StepRefusal("owner_control", ("desktop_control",), "desktop_control_app")
    return StepRefusal("owner_control", ("web_browsing",), "browser_use_control")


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


def _guarded(
    name: str,
    handler: Handler,
    control: OwnerControl,
    trail: ReplayTrail | None,
) -> Handler:
    async def guarded(run: RunContext, arguments: JsonObject) -> ToolResult:
        before = control.get(run.run_id)
        if refused := tool_refusal(before, name):
            note_step_refusal("owner_control")
            return ToolResult(refused, True, refusal=owner_step_refusal(name))
        result = await handler(run, arguments)
        if trail is not None:
            _discard_trail(trail, run, name, before, control.get(run.run_id), result)
        surface = VIEWS.get(name)
        if surface is not None and not result.is_error:
            control.viewed(run.run_id, surface, before.releases)
        note = control_note(result.text, before, control.get(run.run_id), name)
        if note is None:
            return result
        return replace(result, text=f"{result.text}\n{note}")

    return guarded


def _discard_trail(
    trail: ReplayTrail,
    run: RunContext,
    name: str,
    before: RunControl,
    after: RunControl,
    result: ToolResult,
) -> None:
    scope = run.conversation_id
    if not name.startswith("browser_") or REPLAY_BATCH.get() is not None:
        return
    if (
        name in _BREAKS_REPLAY
        or (name == "browser_act" and result.is_error)
        or before.releases
        or after.releases
        or before.owners
        or after.owners
    ):
        trail.invalidate(scope, run.run_id)
        return
    previous = trail.latest(scope)
    if name == "browser_navigate" and previous is not None and previous.run_id == run.run_id:
        trail.invalidate(scope, run.run_id)


def guard_tools(
    registry: ToolRegistry,
    control: OwnerControl,
    trail: ReplayTrail | None = None,
) -> ToolRegistry:
    """Refuse input while the owner holds control, and track known replay breaks."""
    return registry.wrapped(lambda name, handler: _guarded(name, handler, control, trail))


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
            return GateDecision(False, refused, step_refusal=owner_step_refusal(tool))
        decision = await self._gate.check(run, tool, target)
        if tool not in INPUT_TOOLS or not decision.allowed:
            return decision
        # The owner may have taken control while the gate waited on an approval.
        if refused := self._refusal(run, tool):
            note_step_refusal("owner_control")
            return GateDecision(False, refused, step_refusal=owner_step_refusal(tool))
        # Mid-dispatch, ``live`` re-checks control before each input; why
        # it last refused travels in this cell, so the handler whose
        # dispatch it stopped records the owner-control refusal instead
        # of the gate's (task 387).
        owner_refused: list[StepRefusal | None] = [None]

        def controlled() -> bool:
            owner_refused[0] = (
                owner_step_refusal(tool) if self._refusal(run, tool) is not None else None
            )
            return owner_refused[0] is None

        def live_refusal() -> StepRefusal | None:
            if owner_refused[0] is not None:
                return owner_refused[0]
            return decision.live_refusal() if decision.live_refusal is not None else None

        return replace(decision, live=_both(decision.live, controlled), live_refusal=live_refusal)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return self._gate.asks_for_risk(run, tool, target)


def controlled_tools(
    browser: BrowserService,
    desktop: DesktopService,
    gate: Gate,
    *,
    home: Path,
    data_dir: Path,
    replay_trail: ReplayTrail | None = None,
    safari: SafariDesk | None = None,
) -> ToolRegistry:
    """The browser, browser file and desktop tools, refused while the owner holds a run's control.

    The board is the browser service's, which the live route shares. ``home`` is
    where an upload's absolute paths may come from; ``data_dir`` is Max's own
    data, which no upload reads.
    """
    control = browser.owner_control
    controlled = OwnerControlGate(gate, control)
    trail = replay_trail if replay_trail is not None else ReplayTrail()
    web = guard_tools(BrowserTools(browser, controlled, trail).registry(), control, trail)
    replay = BrowserActionTools(
        browser, controlled, web, trail, RecipeStore(data_dir / "browser-actions")
    )
    other = (
        BrowserFileTools.on_this_mac(browser, controlled, home, data_dir)
        .registry()
        .combined(BrowserTabTools(browser, controlled).registry())
        .combined(BrowserNavigationTools(browser, controlled).registry())
        .combined(BrowserExtensionTools.on_this_mac(browser, controlled).registry())
        .combined(DesktopTools(desktop, controlled).registry())
        # The owner's own Safari, one tab per run (task 634).
        .combined(
            SafariTools(
                safari if safari is not None else browser.safari,
                controlled,
                browser.engine_ports,
            ).registry()
        )
        .combined(DesktopApps(controlled).registry())
        .combined(ClipboardTools(MacClipboard(), controlled).registry())
    )
    return web.combined(guard_tools(other, control, trail)).combined(replay.registry())
