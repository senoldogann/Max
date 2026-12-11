"""Gate doubles for tests that exercise tools without the approval policy."""

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget


class FullAutoGate:
    """Allows every action, so a test reaches the tool past the gate."""

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        return GateDecision(True)
