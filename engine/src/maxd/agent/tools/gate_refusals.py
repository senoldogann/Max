"""The typed refusals the approval gate records, and its live re-check.

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit):
the gate decides, this module names a pre-card refusal the way its card
would have named it (task 387) and builds the ``live`` callable every
allowed decision carries, with the reason it last refused.
"""

import asyncio
from collections.abc import Callable
from typing import Protocol

from maxd.agent.run_context import RunContext
from maxd.agent.taint import asks_when_tainted, effective_taint
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import blocked_reason, blocking_category
from maxd.agent.tools.gate_outcome import ENDED_TEXT, GateOutcome, unopened_card_outcome
from maxd.approvals.fill_card import redacted_presentation
from maxd.approvals.presentation import approval_presentation
from maxd.approvals.types import ApprovalOpenRefusal
from maxd.json_types import JsonObject
from maxd.step_refused import RefusalReason, StepRefusal
from maxd.store.gate_state import GateState
from maxd.store.policy import CategoryId

type LivePair = tuple[Callable[[], bool], Callable[[], StepRefusal | None]]


class RunLiveness(Protocol):
    def is_live(self, run: RunContext) -> bool: ...


def redacted_details(run: RunContext, details: JsonObject) -> JsonObject:
    """``details`` with its strings redacted through the run's filled secrets."""
    redacted: JsonObject = {}
    for key, value in details.items():
        if isinstance(value, str):
            redacted[key] = run.activity.redact(value)
        elif isinstance(value, list):
            redacted[key] = [
                run.activity.redact(item) if isinstance(item, str) else item for item in value
            ]
        else:
            redacted[key] = value
    return redacted


def step_refusal(
    reason: RefusalReason,
    run: RunContext,
    tool: str,
    categories: tuple[CategoryId, ...],
    primary: CategoryId | None,
    target: ToolTarget,
) -> StepRefusal:
    """The typed refusal a pre-card gate refusal records (task 387).

    The step is named the way its card would have named it, from the
    same redacted presentation; ``StepRefusal`` drops the control and
    goal arguments, so no page or owner text enters the event.
    """
    presentation = redacted_presentation(
        approval_presentation(
            tool, primary or (categories[0] if categories else "system_settings"), target
        ),
        run.activity.redact,
    )
    return StepRefusal(reason, categories, presentation.title_key, presentation.title_args)


def live_check(
    tokens: RunLiveness,
    snapshot: Callable[[RunContext], GateState],
    run: RunContext,
    tool: str,
    categories: tuple[CategoryId, ...],
    primary: CategoryId | None,
    target: ToolTarget,
    grant_revision: int | None = None,
    *,
    tainted_at_check: bool,
    never_ask_basis: bool = False,
) -> LivePair:
    """The ``live`` re-check and why it last refused (task 387).

    Every allowed decision carries ``live`` so each step of a
    multi-step act re-checks after a Stop and after a policy change to
    Block, not only approved risky steps. One snapshot read; event-loop
    callers run it in a thread, and the desktop driver calls it on its
    worker, so why it refused travels in a cell, not a context: a Block
    or an unreadable policy records an event, a run that ended does not.
    """
    refused: list[StepRefusal | None] = [None]

    def live() -> bool:
        if not tokens.is_live(run):
            refused[0] = None
            return False
        state = snapshot(run)
        if not state.running:
            refused[0] = None
            return False
        if blocking_category(state, categories, run.approval_mode) is not None:
            refused[0] = step_refusal(
                "policy_unreadable" if state.policy is None else "blocked_by_policy",
                run,
                tool,
                categories,
                primary,
                target,
            )
            return False
        mode_on = state.policy is not None and state.policy.never_ask
        # A plan formed before outside content entered the chat cannot use
        # its clean decision for input that now requires an approval card.
        # While Never ask is on that ask is overridden with the rest
        # (task 830); an unreadable policy suppresses nothing.
        if (
            not mode_on
            and not tainted_at_check
            and asks_when_tainted(tool, effective_taint(run, tool))
        ):
            refused[0] = None
            return False
        if never_ask_basis and not mode_on:
            # Allowed only because Never ask was on at check time, and
            # it has been turned off since: a queued batch must not
            # finish under the old permission (task 830). No owner
            # decision is recorded, like the taint refusal above.
            refused[0] = None
            return False
        if grant_revision is not None and (
            state.policy is None or state.policy.revision != grant_revision
        ):
            # A policy change ends a run grant mid-batch (task 392).
            refused[0] = None
            return False
        refused[0] = None
        return True

    return live, lambda: refused[0]


async def refused_without_card(
    snapshot: Callable[[RunContext], GateState],
    run: RunContext,
    tool: str,
    target: ToolTarget,
    categories: tuple[CategoryId, ...],
    primary: CategoryId,
    summary: str,
    refusal: ApprovalOpenRefusal,
) -> GateOutcome:
    """The truthful refusal when no card opened (task 424)."""
    match refusal:
        case "blocked":
            # A Block landed between the policy read and the card
            # opening; the store left no pending card to allow.
            # One fresh snapshot, off the loop (task 397).
            state = await asyncio.to_thread(snapshot, run)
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
