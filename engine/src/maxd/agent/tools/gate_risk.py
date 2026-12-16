"""Whether a call would ask because of its target's risk category.

Split from :mod:`maxd.agent.tools.approval_gate` (the 400-line limit).
"""

from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.taint import asks_when_tainted, effective_taint
from maxd.agent.tools.gate import ToolTarget
from maxd.agent.tools.gate_categories import applicable_categories, risk_categories
from maxd.agent.tools.gate_never_ask import never_ask_floor
from maxd.store.policy import Policy, gate_result


def asks_for_risk(
    read_policy: Callable[[], Policy | None], run: RunContext, tool: str, target: ToolTarget
) -> bool:
    """Whether ``check`` would ask because of the target's risk category.

    Reads the policy fresh (``read_policy``) under the run's mode. Full
    Auto with Inherit never asks, so its batches run whole, except a
    tainted ``web_fetch`` (task 358). A Block or an unreadable policy is
    not an ask: ``check`` refuses that step.
    """
    tainted = effective_taint(run, tool)
    risks = risk_categories(tool, target, tainted)
    if not risks:
        return False
    categories, _ = applicable_categories(tool, target, tainted)
    policy = read_policy()
    if policy is None:
        return False
    mode = run.approval_mode
    never_ask = policy.never_ask and not never_ask_floor(tool, target, tainted, categories)
    results = {
        c: gate_result(c, policy.choice_for(c), mode, tainted, never_ask) for c in categories
    }
    if "block" in results.values():
        return False
    return asks_when_tainted(tool, tainted) or any(results.get(risk) == "ask" for risk in risks)
