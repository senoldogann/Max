"""Interactive approvals, applied only to the run's fixed mode."""

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import ApprovalCategory, ApprovalRequest

_CATEGORIES: dict[RiskCategory, ApprovalCategory] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
}


class ApprovalGate:
    def __init__(self, broker: ApprovalBroker, tokens: RunTokens) -> None:
        self.broker = broker
        self.tokens = tokens

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        if run.approval_mode == "full_auto":
            return GateDecision(True)
        if run.schedule_id is not None:
            return GateDecision(False, "Scheduled approvals are not available yet.")
        if not self.tokens.is_live(run):
            return GateDecision(False, "This run has ended. The action was not taken.")
        category = (
            RiskCategory.SYSTEM_SETTINGS
            if tool == "memory_write" and target.name == "soul"
            else classify(classifier_target(tool, target)).category
        )
        if category == RiskCategory.NONE:
            return GateDecision(True)
        details = target_details(target)
        kind = _CATEGORIES[category]
        summary = approval_summary(kind, details)
        status = await self.broker.request(
            ApprovalRequest(run.run_id, tool, kind, summary, details)
        )
        if status != "allowed":
            return GateDecision(
                False,
                f"The owner did not approve this: {summary}. "
                "Do not retry this or an equivalent action.",
            )

        def live() -> bool:
            return self.tokens.is_live(run) and self.broker.store.is_running(run.run_id)

        if not live():
            return GateDecision(False, "This run has ended. The action was not taken.")
        return GateDecision(True, live=live)
