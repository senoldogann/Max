"""Task 597 review: a hold landing during an approval stops execution.

The dispatch wait guards call entry and return, but a card approved
from another device while the owner holds the run must not execute
under their hands — for shell and memory tools as much as the input
tools, and for an extension load while another run is held.
"""

import asyncio

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.owner_control import OwnerControlGate
from maxd.live.handoff import OwnerControl

RUN = RunContext("run-1", "ask_risky", None, "chat-1", ConversationTaint(False))
TARGET = ToolTarget("example.test", "act")


class _TakeOverWhileAsking:
    """A gate whose approval wait ends with the owner holding a run."""

    def __init__(self, control: OwnerControl, held_run: str) -> None:
        self._control = control
        self._held_run = held_run

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self._control.take_over(self._held_run, "phone")
        return GateDecision(True, live=lambda: True)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return True


def test_a_shell_card_approved_during_a_hold_does_not_execute() -> None:
    async def main() -> None:
        control = OwnerControl()
        gate = OwnerControlGate(_TakeOverWhileAsking(control, RUN.run_id), control)
        decision = await gate.check(RUN, "shell_run", TARGET)
        assert not decision.allowed
        assert "owner_has_control" in decision.reason
        assert decision.step_refusal is not None
        assert decision.step_refusal.reason == "owner_control"

    asyncio.run(main())


def test_a_read_card_approved_during_a_hold_still_runs() -> None:
    async def main() -> None:
        control = OwnerControl()
        gate = OwnerControlGate(_TakeOverWhileAsking(control, RUN.run_id), control)
        decision = await gate.check(RUN, "browser_look", TARGET)
        assert decision.allowed

    asyncio.run(main())


def test_an_extension_card_approved_while_another_run_is_held_refuses() -> None:
    async def main() -> None:
        control = OwnerControl()
        gate = OwnerControlGate(_TakeOverWhileAsking(control, "other-run"), control)
        decision = await gate.check(RUN, "browser_extension_load", TARGET)
        assert not decision.allowed
        assert "another run's live view" in decision.reason
        # The same hold does not refuse this run's own desktop act at the
        # gate: cross-run desktop is the documented limit (task 597).
        control2 = OwnerControl()
        gate2 = OwnerControlGate(_TakeOverWhileAsking(control2, "other-run"), control2)
        assert (await gate2.check(RUN, "desktop_act", TARGET)).allowed

    asyncio.run(main())


def test_live_refuses_after_a_take_over_for_shell() -> None:
    async def main() -> None:
        control = OwnerControl()

        class _Allow:
            async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
                return GateDecision(True, live=lambda: True)

            def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
                return False

        gate = OwnerControlGate(_Allow(), control)
        decision = await gate.check(RUN, "shell_run", TARGET)
        assert decision.allowed and decision.live is not None and decision.live()
        control.take_over(RUN.run_id, "phone")
        assert not decision.live()
        assert decision.live_refusal is not None
        refusal = decision.live_refusal()
        assert refusal is not None and refusal.reason == "owner_control"

    asyncio.run(main())
