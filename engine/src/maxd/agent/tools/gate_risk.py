"""Whether the gate would ask because of a call's risk category."""

from maxd.agent.taint import asks_when_tainted
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import applicable_categories, risk_categories
from maxd.schedules.models import ApprovalMode
from maxd.store.policy import Policy, gate_result


def risk_asks(
    policy: Policy | None, mode: ApprovalMode, tool: str, target: ToolTarget, tainted: bool
) -> bool:
    """Whether ``check`` would ask because of the target's risk category.

    Full Auto with Inherit never asks, so its batches run whole, except a
    tainted ``web_fetch`` (task 358). A Block or an unreadable policy
    (None) is not an ask: ``check`` refuses that step. Under Never ask
    (task 830) nothing asks.
    """
    risks = risk_categories(tool, target, tainted)
    if not risks or policy is None or policy.never_ask:
        return False
    categories, _ = applicable_categories(tool, target, tainted)
    results = {c: gate_result(c, policy.choice_for(c), mode, tainted) for c in categories}
    if "block" in results.values():
        return False
    return asks_when_tainted(tool, tainted) or any(results.get(risk) == "ask" for risk in risks)
