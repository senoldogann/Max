"""Task 597: repeated owner-hold refusals are a wait, not a loop for the watchdog.

Found when merging main's progress watchdog (task 339) into the owner-control
pause: a held run's call comes back refused once per wait slice, and the model
repeats it, so the same failing call three times in a row would have nudged and
then stopped a run that was only waiting for the owner.
"""

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.dispatch import dispatch_tool
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.live.handoff import OWNER_REFUSAL, OwnerControl
from support.virtual_clock import LoopTime, run_on_virtual_clock

RUN = RunContext("run-1", "full_auto", None, "chat-1", ConversationTaint(False))


def test_a_call_refused_again_and_again_under_a_hold_is_never_judged_a_loop() -> None:
    """Task 597: ten slices of the same refused call add no watchdog verdict."""

    async def main() -> None:
        control = OwnerControl(clock=LoopTime.monotonic)

        async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
            return ToolResult("ran", False)

        registry = ToolRegistry(((ToolSpec("shell_run", "run", {}), handler),))
        control.take_over(RUN.run_id, "phone")
        for _ in range(10):
            result = await dispatch_tool(RUN, registry, "shell_run", {}, control)
            assert result.text == OWNER_REFUSAL
        assert RUN.activity.stop_reason() is None

    run_on_virtual_clock(main())
