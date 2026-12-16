"""The Never ask mode's part of an approval check (task 830).

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit). The
mode only turns an Ask from the policy or Ask Risky into Allow; the floor
below names every call that keeps its card, and ``never_ask_outcome``
decides a call the mode resolves without one.
"""

import asyncio
from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.taint import asks_when_tainted
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_card import build_card
from maxd.agent.tools.gate_categories import always_asks, never_asks
from maxd.agent.tools.gate_clipboard import clipboard_write_live
from maxd.agent.tools.gate_outcome import ENDED_TEXT, GateOutcome, unopened_card_outcome
from maxd.agent.tools.gate_refusals import LivePair, RunLiveness
from maxd.approvals.broker import ApprovalBroker
from maxd.store.gate_state import GateState
from maxd.store.policy import CategoryId, gate_result, taint_asks

#: The refusal when the owner turned the mode off while its card was open.
TURNED_OFF_TEXT = (
    "Never ask was turned off before this ran, so it was not taken. "
    "Do not retry this or an equivalent action."
)

type LiveFor = Callable[..., LivePair]


def never_ask_floor(
    tool: str, target: ToolTarget, tainted: bool, categories: tuple[CategoryId, ...]
) -> bool:
    """Whether the call asks even while Never ask is on.

    Every ask that holds in every mode, Full Auto included, stays: the
    forced asks (``always_asks``: card fills, login creation, clipboard
    reads, IDENTITY.md and SOUL.md writes, uploads, extensions, schedules,
    Mail and Messages), the tool-level taint ask and a category's taint ask.
    The words asking for these may come from a hostile page.
    """
    return (
        always_asks(tool, target)
        or asks_when_tainted(tool, tainted)
        or any(taint_asks(category, tainted) for category in categories)
    )


def mode_live(
    live_for: LiveFor,
    run: RunContext,
    tool: str,
    categories: tuple[CategoryId, ...],
    primary: CategoryId,
    target: ToolTarget,
    tainted: bool,
    basis: bool,
) -> LivePair:
    """``live`` carrying the Never ask basis. A taint ask is a floor, so
    the clipboard-write taint wrapper applies here too."""
    live, live_refusal = live_for(
        run,
        tool,
        categories,
        primary,
        target,
        None,
        tainted_at_check=tainted,
        never_ask_basis=basis,
    )
    if tool == "desktop_clipboard_write":
        live = clipboard_write_live(live, run.taint.is_set, tainted)
    return live, live_refusal


async def never_ask_outcome(
    broker: ApprovalBroker,
    tokens: RunLiveness,
    state: GateState,
    live_for: LiveFor,
    run: RunContext,
    tool: str,
    target: ToolTarget,
    categories: tuple[CategoryId, ...],
    primary: CategoryId,
    tainted: bool,
    floor: bool,
) -> GateOutcome:
    """The decision for a call the mode resolves; a Block was refused
    before. It creates no site rule or grant. ``never_ask`` on the outcome
    says the mode answered an Ask the call would otherwise have shown."""
    assert state.policy is not None, "the caller refused an unreadable policy"
    mode = run.approval_mode
    raw_ask = any(
        gate_result(category, state.policy.choice_for(category), mode, tainted) == "ask"
        for category in categories
    )
    # No basis if it would have run anyway (rule, grant or no card).
    granted = categories == ("desktop_control",) and broker.has_run_grant(
        run.run_id, state.policy.revision
    )
    basis = raw_ask and not (never_asks(tool) or granted or state.site_allowed)
    if not tokens.is_live(run) or not state.running:
        return GateOutcome(GateDecision(False, ENDED_TEXT), reason="ended")
    if basis:
        # An owner Deny or a timeout earlier in this run sticks under the
        # mode too, as it does for a card (task 424).
        earlier = await asyncio.to_thread(broker.store.earlier_unanswered, run.run_id)
        if earlier is not None:
            summary = build_card(
                run, tool, target, categories, primary, None, False, 0, forced=floor
            ).summary
            return unopened_card_outcome(earlier, summary)
    live, live_refusal = mode_live(live_for, run, tool, categories, primary, target, tainted, basis)
    return GateOutcome(GateDecision(True, live=live, live_refusal=live_refusal), never_ask=basis)
