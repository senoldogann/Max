"""Gate doubles for tests that exercise tools without the approval policy."""

from maxd.agent.gate.classifier import classify
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.targets import classifier_target


class FullAutoGate:
    """Allows every action, so a test reaches the tool past the gate.

    The decision carries a live check that always passes, as the
    real gate's does: a vault fill fails closed without one.
    """

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


class ApprovingAskRiskyGate:
    """Asks about every risky target, as Ask Risky does, and the owner approves."""

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return classify(classifier_target(tool, target)).risky
