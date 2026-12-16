"""The gate's Never ask branch (task 830, docs/never-ask.md).

The owner's decision: while Never ask is on, every ask (a policy or Ask
Risky Ask, a taint ask, a forced every-mode ask) runs as Allow with no card
and no site rule or grant. Block and the hard refusals were applied before
this branch. An owner Deny or an unanswered timeout earlier in the run still
refuses an action that would otherwise have asked.
"""

import asyncio
from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_card import build_card
from maxd.agent.tools.gate_categories import never_asks
from maxd.agent.tools.gate_outcome import ENDED_TEXT, GateOutcome, unopened_card_outcome
from maxd.agent.tools.gate_refusals import LivePair, RunLiveness
from maxd.approvals.broker import ApprovalBroker
from maxd.schedules.models import ApprovalMode
from maxd.store.gate_state import GateState
from maxd.store.policy import CategoryId, Policy, gate_result

MODE_OFF_TEXT = (
    "Never ask was turned off before this ran, so it was not taken. "
    "Do not retry this or an equivalent action."
)


def never_ask_basis(
    tool: str,
    categories: tuple[CategoryId, ...],
    policy: Policy,
    mode: ApprovalMode,
    tainted: bool,
    forced: bool,
    granted: bool,
    site_allowed: bool,
) -> bool:
    """Whether the call runs only because Never ask is on: it would have
    asked without the mode, and no rule, grant or no-card tool covers it."""
    raw_ask = any(
        gate_result(category, policy.choice_for(category), mode, tainted) == "ask"
        for category in categories
    )
    return (forced or raw_ask) and not (
        never_asks(tool) or granted or (not forced and site_allowed)
    )


def mode_live(
    live_for: Callable[..., LivePair],
    run: RunContext,
    tool: str,
    categories: tuple[CategoryId, ...],
    primary: CategoryId,
    target: ToolTarget,
    tainted: bool,
    basis: bool,
) -> LivePair:
    """``live`` carrying the Never ask basis, no clipboard taint wrapper:
    a taint change is an ask the mode overrides."""
    return live_for(
        run,
        tool,
        categories,
        primary,
        target,
        None,
        tainted_at_check=tainted,
        never_ask_basis=basis,
    )


async def never_ask_outcome(
    broker: ApprovalBroker,
    tokens: RunLiveness,
    live_for: Callable[..., LivePair],
    run: RunContext,
    tool: str,
    target: ToolTarget,
    categories: tuple[CategoryId, ...],
    primary: CategoryId,
    forced: bool,
    state: GateState,
    policy: Policy,
    tainted: bool,
) -> GateOutcome:
    """The decision for a call that reached the ask stage with the mode on."""
    granted = (
        not forced
        and categories == ("desktop_control",)
        and broker.has_run_grant(run.run_id, policy.revision)
    )
    basis = never_ask_basis(
        tool, categories, policy, run.approval_mode, tainted, forced, granted, state.site_allowed
    )
    if not tokens.is_live(run) or not state.running:
        return GateOutcome(GateDecision(False, ENDED_TEXT), reason="ended")
    if basis:
        # The owner's earlier Deny, or a timeout, sticks for the rest of
        # the run under the mode too, as it does for a card (task 424).
        earlier = await asyncio.to_thread(broker.store.earlier_unanswered, run.run_id)
        if earlier is not None:
            summary = build_card(run, tool, target, categories, primary, None, False, 0).summary
            return unopened_card_outcome(earlier, summary)
    live, live_refusal = mode_live(live_for, run, tool, categories, primary, target, tainted, basis)
    return GateOutcome(GateDecision(True, live=live, live_refusal=live_refusal), never_ask=basis)
