"""Approvals, applied only to the run's fixed mode, chat or scheduled."""

from maxd.agent.gate.classifier import RiskCategory, classify
from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.targets import classifier_target
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.presentation import approval_presentation, presentation_json
from maxd.approvals.summary import approval_summary, target_details
from maxd.approvals.types import ApprovalCategory, ApprovalRequest

_CATEGORIES: dict[RiskCategory, ApprovalCategory] = {
    RiskCategory.PAYMENT: "payment",
    RiskCategory.SEND: "send",
    RiskCategory.DELETE: "delete",
    RiskCategory.SYSTEM_SETTINGS: "system_settings",
}

_ENDED = "This run has ended. The action was not taken."


class ApprovalGate:
    def __init__(self, broker: ApprovalBroker, tokens: RunTokens) -> None:
        self.broker = broker
        self.tokens = tokens

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        def live() -> bool:
            return self.tokens.is_live(run) and self.broker.store.is_running(run.run_id)

        # Every allowed decision carries ``live`` so each step of a
        # multi-step act re-checks after a Stop, not only approved risky
        # steps. A run that has already ended is never allowed, full_auto
        # included.
        if run.approval_mode == "full_auto":
            if not live():
                return GateDecision(False, _ENDED)
            return GateDecision(True, live=live)
        if not self.tokens.is_live(run):
            return GateDecision(False, _ENDED)
        category = (
            RiskCategory.SYSTEM_SETTINGS
            if tool == "memory_write" and target.name == "soul"
            else classify(classifier_target(tool, target)).category
        )
        if category == RiskCategory.NONE:
            return GateDecision(True, live=live)
        details = target_details(target)
        kind = _CATEGORIES[category]
        summary = approval_summary(kind, details)
        presentation = approval_presentation(tool, kind, target)
        details["presentation"] = presentation_json(presentation)
        status = await self.broker.request(
            ApprovalRequest(
                run.run_id,
                tool,
                kind,
                summary,
                details,
                title_key=presentation.title_key,
                title_args=presentation.title_args,
                icon=presentation.icon,
                details=presentation.details,
            )
        )
        if status != "allowed":
            return GateDecision(
                False,
                f"The owner did not approve this: {summary}. "
                "Do not retry this or an equivalent action.",
            )
        if not live():
            return GateDecision(False, _ENDED)
        return GateDecision(True, live=live)
