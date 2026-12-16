"""The approval card one gate check shows the owner.

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line and
60-line limits, task 604). Building the card is pure apart from the
run's redactor: the summary, the details and the presentation are
owner-facing, and the target can carry a filled secret (a page echo,
a field name), so all three are redacted before they reach a card or
the trail.
"""

from dataclasses import dataclass, replace

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import CALENDAR_WRITES, action_categories
from maxd.agent.tools.gate_refusals import redacted_details
from maxd.approvals.fill_card import redacted_presentation
from maxd.approvals.presentation import approval_presentation, presentation_json
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import ApprovalPresentation, ApprovalRequest
from maxd.schedules.models import ApprovalMode
from maxd.store.policy import CategoryId, Policy, effective_result
from maxd.store.site_rules import SiteRule


@dataclass(frozen=True, slots=True)
class ApprovalCard:
    """One card to open, and the words the refusal paths quote back."""

    request: ApprovalRequest
    summary: str
    presentation: ApprovalPresentation
    revision: int = 0


def taint_reason(
    tool: str,
    target: ToolTarget,
    categories: tuple[CategoryId, ...],
    tainted: bool,
    policy: Policy,
    mode: ApprovalMode,
) -> str | None:
    """Explain a pending card only if this same snapshot would allow a clean call."""
    calendar = tool in CALENDAR_WRITES and target.tainted
    if not (tainted or calendar):
        return None
    # Keep explicit choices even on categories added only for outside text.
    if any(policy.choice_for(c) not in ("inherit", "allow") for c in categories):
        return None
    # A payment may independently need a fresh confirmation. Never replay it here.
    if tool == "browser_act" and "payment" in categories:
        return None
    clean = replace(target, tainted=False) if calendar else target
    ordinary, _, forced = action_categories(tool, clean, False)
    if forced or any(effective_result(c, policy.choice_for(c), mode) != "allow" for c in ordinary):
        return None
    return "tainted"


def build_card(
    run: RunContext,
    tool: str,
    target: ToolTarget,
    categories: tuple[CategoryId, ...],
    primary: CategoryId,
    rule: SiteRule | None = None,
    scope_offered: bool = False,
    revision: int = 0,
    ask_reason: str | None = None,
) -> ApprovalCard:
    """The redacted card for one gated step."""
    details = redacted_details(run, target_details(target))
    # Kept on every card so decide-time revalidation cannot drop the
    # served-locally fact a forged or stale offer would hide (task 246).
    details["local_network"] = target.local_network
    if rule is not None:
        details["site_rule"] = {"scheme": rule.scheme, "host": rule.host}
    summary = run.activity.redact(approval_summary(primary, details))
    presentation = redacted_presentation(
        approval_presentation(tool, primary, target), run.activity.redact
    )
    if ask_reason is not None:
        presentation = replace(presentation, ask_reason=ask_reason)
    details["presentation"] = presentation_json(presentation)
    request = ApprovalRequest(
        run.run_id,
        tool,
        primary,
        summary,
        details,
        categories=categories,
        title_key=presentation.title_key,
        title_args=presentation.title_args,
        icon=presentation.icon,
        details=presentation.details,
        full_text=presentation.full_text,
        scope_offered=scope_offered,
        ask_reason=ask_reason,
    )
    return ApprovalCard(request, summary, presentation, revision)
