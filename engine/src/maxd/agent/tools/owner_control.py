"""Hold a run's tools while the owner holds control of its live view.

The wait itself lives in ``dispatch_tool`` (task 597): every tool call of
a held run blocks there until the hand-back, so the model cannot act on
the page, ask the owner or end the run meanwhile. Two inner seams share
the same ``OwnerControl`` board and stay instant refusals, so a call that
reaches them while held (a replay's inner steps, a take-over mid-dispatch
or after an approval) stops cleanly instead of waiting mid-recipe; the
outer wait then holds the call and it does not run after the hand-back
without a fresh look:

- ``guard_tools`` wraps the tool handlers. An input tool is refused before
  it resolves anything while the owner holds control, and a ref-based act
  is refused when its view predates the latest hand-back. A view tool that
  succeeds stamps its surface with the release count it started at.
- ``OwnerControlGate`` wraps the approval gate, so an act that waited on
  the owner's approval is checked again once the gate answers, and every
  step re-checks control right before its input through ``live``.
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
    CROSS_OWNER_REFUSAL,
    OWNER_HAS_CONTROL,
    OWNER_REFUSAL,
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

#: Tools that send input to a page or an app: refused by the inner guards
#: while the owner holds control, and skipped after a waited hand-back.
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

#: Tools that change the page or the app, so a call that waited through a
#: hold does not run on the hand-back: it returns look-first instead, and
#: the model repeats it on a fresh view if it is still needed. A replay
#: navigates and acts, so it is page-changing even though its inner steps
#: are the guarded ones. Reads and non-page tools that waited just run; a
#: waited ``browser_look`` is itself the fresh look.
PAGE_CHANGING_TOOLS = INPUT_TOOLS | {"browser_action_run"}

#: Tools that act on the shared browser profile, so they wait while the
#: owner holds any run, not only their own (task 597): an extension load
#: runs in every tab, including the held one.
CROSS_RUN_TOOLS = frozenset({"browser_extension_load", "browser_extension_remove"})

#: Tools that only read, so they may run while the owner holds the run
#: (their result still waits in ``dispatch_tool`` before the model sees
#: it). Every other tool is refused by the gate when a hold lands during
#: its approval, so nothing executes under the owner's hands (task 597
#: review); an unknown future tool fails closed.
READ_TOOLS = frozenset(
    {
        "browser_look",
        "browser_find",
        "browser_screenshot",
        "browser_links",
        "browser_wait_text",
        "browser_console",
        "browser_network",
        "browser_extract",
        "browser_extension_list",
        "desktop_look",
        "desktop_search",
        "desktop_apps",
        "vault_list",
        "goal_list",
        "schedule_list",
        "memory_recall",
        "calendar_events",
        "reminders_list",
        "shell_poll",
        "web_search",
        "flight_search",
        "messages_read",
        "web_fetch",
        "watch_video",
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
    "Look again before the next action."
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


#: The refusal a call of an ended run gets, in the gate's words.
ENDED_REFUSAL = "This run has ended. The action was not taken."


def look_first_refusal() -> str:
    """The tool error for a page-changing call that waited through a hold.

    It did not run on the hand-back: the page is as the owner left it, so
    the model looks first and repeats the call only if still needed.
    """
    return (
        f"error [{VIEW_BEFORE_RELEASE}]: The owner held control of this run's live view "
        "during this call, so it did not finish. Look first with browser_look or "
        "desktop_look, then repeat the call on the new view if it is still needed."
    )


def tool_refusal(control: RunControl, tool: str) -> str | None:
    """The tool error for calling ``tool`` under ``control``, or ``None`` when it may run.

    An ended run is refused first, whatever the tool: ``forget`` clears
    the owners, and that must never read as a hand-back (task 597).
    """
    if control.ended:
        return ENDED_REFUSAL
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
            if before.ended:
                note_step_refusal("run_ended")
                return ToolResult(refused, True)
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
    """Guard input while the owner holds control, and track known replay breaks."""
    return registry.wrapped(lambda name, handler: _guarded(name, handler, control, trail))


def _both(first: Callable[[], bool] | None, second: Callable[[], bool]) -> Callable[[], bool]:
    if first is None:
        return second
    return lambda: first() and second()


class OwnerControlGate:
    """A gate that also refuses input tools while the owner holds control.

    The refusals stay instant (task 597): the wait is the outer
    ``dispatch_tool`` loop's, which holds the call when one of these
    refusals lands during it.
    """

    def __init__(self, gate: Gate, control: OwnerControl) -> None:
        self._gate = gate
        self._control = control

    def _refusal(self, run: RunContext, tool: str) -> str | None:
        return tool_refusal(self._control.get(run.run_id), tool)

    def _refused(self, run: RunContext, tool: str) -> GateDecision | None:
        """The instant refusal for ``tool`` now, or ``None`` when it may run."""
        refused = self._refusal(run, tool)
        if refused is None:
            return None
        if self._control.get(run.run_id).ended:
            note_step_refusal("run_ended")
            return GateDecision(False, refused)
        note_step_refusal("owner_control")
        return GateDecision(False, refused, step_refusal=owner_step_refusal(tool))

    def _held_refused(self, run: RunContext, tool: str) -> GateDecision | None:
        """The refusal when a hold landed during ``tool``'s approval.

        Every non-read tool is covered, not only the input tools: a
        ``shell_run`` card approved from another device while the owner
        holds the run must not execute under their hands. An extension
        load or remove is also refused while another run is held.
        """
        state = self._control.get(run.run_id)
        if state.ended:
            note_step_refusal("run_ended")
            return GateDecision(False, ENDED_REFUSAL)
        if tool in READ_TOOLS:
            return None
        if state.owners:
            note_step_refusal("owner_control")
            return GateDecision(False, OWNER_REFUSAL, step_refusal=owner_step_refusal(tool))
        if tool in CROSS_RUN_TOOLS and self._control.any_held():
            note_step_refusal("owner_control")
            return GateDecision(False, CROSS_OWNER_REFUSAL, step_refusal=owner_step_refusal(tool))
        # A stale view still refuses a view act, as before.
        return self._refused(run, tool)

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        # Before the gate, so the owner is not asked about an action that cannot run.
        if refused := self._refused(run, tool):
            return refused
        decision = await self._gate.check(run, tool, target)
        if not decision.allowed or tool in READ_TOOLS:
            return decision
        # The owner may have taken control while the gate waited on an approval.
        if refused := self._held_refused(run, tool):
            return refused
        # Mid-dispatch, ``live`` re-checks control before each input; why
        # it last refused travels in this cell, so the handler whose
        # dispatch it stopped records the owner-control refusal instead
        # of the gate's (task 387).
        owner_refused: list[StepRefusal | None] = [None]

        def controlled() -> bool:
            # An ended run records no owner-control refusal: it simply ended.
            state = self._control.get(run.run_id)
            held = not state.ended and (
                bool(state.owners)
                or (tool in CROSS_RUN_TOOLS and self._control.any_held())
                or self._refusal(run, tool) is not None
            )
            owner_refused[0] = owner_step_refusal(tool) if held else None
            return not held and not state.ended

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
    """The browser, browser file and desktop tools, guarded while the owner holds a run.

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
        .combined(DesktopTools(desktop, controlled, browser.escape_stop).registry())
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
