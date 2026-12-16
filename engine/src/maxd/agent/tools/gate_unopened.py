"""The refusal when an approval card could not open (task 424).

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit).
"""

import asyncio
from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import blocked_reason, blocking_category
from maxd.agent.tools.gate_outcome import ENDED_TEXT, GateOutcome, unopened_card_outcome
from maxd.agent.tools.gate_refusals import step_refusal
from maxd.approvals.types import ApprovalOpenRefusal
from maxd.step_refused import RefusalReason
from maxd.store.gate_state import GateState
from maxd.store.policy import CategoryId


async def refused_without_card(
    read_state: Callable[[RunContext], GateState],
    run: RunContext,
    tool: str,
    target: ToolTarget,
    categories: tuple[CategoryId, ...],
    primary: CategoryId,
    summary: str,
    refusal: ApprovalOpenRefusal,
) -> GateOutcome:
    """The truthful refusal when no card opened."""
    match refusal:
        case "blocked":
            # A Block landed between the policy read and the card
            # opening; the store left no pending card to allow.
            # One fresh snapshot, off the loop (task 397).
            state = await asyncio.to_thread(read_state, run)
            blocking = blocking_category(state, categories, run.approval_mode)
            reason: RefusalReason = (
                "blocked_by_policy" if state.policy is not None else "policy_unreadable"
            )
            return GateOutcome(
                GateDecision(
                    False,
                    blocked_reason(blocking or primary),
                    step_refusal=step_refusal(reason, run, tool, categories, primary, target),
                ),
                reason="block",
            )
        case "not_running":
            return GateOutcome(GateDecision(False, ENDED_TEXT), reason="ended")
        case "already_pending" | "earlier_denied" | "earlier_expired":
            return unopened_card_outcome(refusal, summary)
