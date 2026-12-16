"""One gate check's answer and what its diagnostics line says about it.

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit). The
check returns this value instead of setting context variables, so a line
can never read a neighbour check's state (task 478).
"""

from dataclasses import dataclass
from typing import Literal

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.gate_categories import line_category
from maxd.approvals.broker import ApprovalAnswer
from maxd.approvals.types import ApprovalResolution
from maxd.desktop.protected import (
    PROTECTED_APP_BUNDLE_IDS,
    PROTECTED_INPUT_DENIED,
    REFUSED_APP_BUNDLE_IDS,
    refused_app_message,
)
from maxd.desktop.service import MAX_BUNDLE_IDS, SELF_CONTROL_DENIED
from maxd.diagnostics.current import write_line
from maxd.diagnostics.lines import GateDecision as GateDecisionLine
from maxd.diagnostics.lines import GateReason
from maxd.tool_steps import ToolStepReason

_MAX_FOLDED = frozenset(bundle.casefold() for bundle in MAX_BUNDLE_IDS)
_PROTECTED_FOLDED = frozenset(bundle.casefold() for bundle in PROTECTED_APP_BUNDLE_IDS)
_REFUSED_FOLDED = frozenset(bundle.casefold() for bundle in REFUSED_APP_BUNDLE_IDS)

#: What a check says when the run ended before the call could go ahead.
ENDED_TEXT = "This run has ended. The action was not taken."


#: The step reason each gate refusal records on the tool call it stopped.
STEP_REASONS: dict[GateReason, ToolStepReason] = {
    "owner": "owner_denied",
    "block": "policy_blocked",
    "expired": "approval_expired",
    "already_asking": "already_asking",
    "policy_unreadable": "policy_unreadable",
    "ended": "run_ended",
    "hard_deny": "hard_denied",
    "unshowable": "unshowable",
}


@dataclass(frozen=True, slots=True)
class GateOutcome:
    """One check's answer and what its sink line says about it.

    ``asked`` is whether the owner was shown a card, so the line can say
    ``asked`` rather than a plain ``allowed`` or ``refused``; ``resolution``
    is the broker's answer when a card was shown (a support reader needs
    it to tell "I said no" from "it timed out"), ``request_id`` the device
    request that decided it, and ``reason`` why the check refused.
    """

    decision: GateDecision
    asked: bool = False
    resolution: ApprovalResolution | None = None
    request_id: str | None = None
    reason: GateReason | None = None
    #: Allowed only because Never ask was on (task 830), so the line
    #: and the step record never read as the owner's own allow.
    never_ask: bool = False


def hard_deny_text(tool: str, target: ToolTarget) -> str | None:
    """The refusal no policy choice or approval overrides, or ``None``.

    Bundle IDs compare case-folded: Launch Services resolves them
    case-insensitively, so a wrong-case ID is the same app (task 323).
    """
    if tool == "shell_run" and "refused" in target.shell_kinds:
        # Defense in depth: the tool refuses sudo before the gate, and no
        # approval may allow it here either.
        return "sudo is refused; the owner runs it."
    if tool != "desktop_act":
        return None
    bundle = (target.app_bundle_id or "").casefold()
    if bundle in _MAX_FOLDED:
        return SELF_CONTROL_DENIED
    if bundle in _PROTECTED_FOLDED:
        # Native input into a protected app, always (task 226).
        return PROTECTED_INPUT_DENIED
    if target.app_bundle_id and bundle in _REFUSED_FOLDED:
        # A refused system agent never reaches a card, so Ask mode cannot
        # approve what the driver would refuse anyway (task 323 round 2).
        return refused_app_message(target.app_bundle_id)
    return None


def write_gate_line(
    run: RunContext, tool: str, target: ToolTarget, tainted: bool, outcome: GateOutcome
) -> None:
    """The sink's gate line, from what this check decided."""
    allowed = outcome.decision.allowed
    if outcome.never_ask and allowed:
        verdict = "never_ask"
    else:
        verdict = "asked" if outcome.asked else ("allowed" if allowed else "refused")
    write_line(
        GateDecisionLine(
            run.run_id,
            outcome.request_id,
            tool,
            verdict,
            line_category(tool, target, tainted),
            outcome.resolution,
            outcome.reason,
        )
    )


def cancelled_outcome(answer: ApprovalAnswer | None) -> GateOutcome:
    """The line for a check cancelled while it waited: the owner's own
    answer when the card was already decided, ``expired`` when still open."""
    return GateOutcome(
        GateDecision(False, ENDED_TEXT),
        asked=answer is not None,
        resolution=answer.resolution if answer is not None else None,
        request_id=answer.request_id if answer is not None else None,
        reason="ended",
        never_ask=answer.never_ask if answer is not None else False,
    )


def unopened_card_outcome(
    refusal: Literal["already_pending", "earlier_denied", "earlier_expired"], summary: str
) -> GateOutcome:
    """The refusal when no card opened because of another card of the run (task 424)."""
    match refusal:
        case "already_pending":
            text = (
                "Another approval card for this run is already waiting for "
                "the owner, so this action was not shown to them and was "
                f"not taken: {summary}. Do not retry it until that card "
                "is decided."
            )
            return GateOutcome(GateDecision(False, text), reason="already_asking")
        case "earlier_denied":
            text = (
                "The owner denied an earlier approval in this run, so no "
                f"new card was shown for this action: {summary}. "
                "Do not retry this or an equivalent action."
            )
            return GateOutcome(GateDecision(False, text), reason="owner")
        case "earlier_expired":
            text = (
                "An earlier approval in this run expired unanswered, so "
                f"no new card was shown for this action: {summary}. "
                "Do not retry this or an equivalent action."
            )
            return GateOutcome(GateDecision(False, text), reason="expired")
