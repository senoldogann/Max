"""Task 597: the watchdog pauses while the owner holds a run.

Lead decision (msg 4943): the 30-minute watchdog pauses during a hold,
and a continuous hold past 60 minutes ends the run as
``owner_hold_expired``, not ``timed_out``. Virtual-clock tests; the
dispatch wait itself is ``test_owner_wait.py``.
"""

import asyncio
from typing import Literal

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.dispatch import dispatch_tool
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.api.run_limits import RunLimits
from maxd.api.run_watchdogs import RunWatchdogs
from maxd.live.handoff import OwnerControl
from maxd.providers.base import Error
from support.virtual_clock import LoopTime, run_on_virtual_clock

RUN = RunContext("run-1", "full_auto", None, "chat-1", ConversationTaint(False))
OTHER = RunContext("run-2", "full_auto", None, "chat-2", ConversationTaint(False))


def _board() -> OwnerControl:
    return OwnerControl(clock=LoopTime.monotonic)


def _registry(calls: list[str], name: str) -> ToolRegistry:
    async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
        calls.append(name)
        return ToolResult(f"{name} ran", False)

    return ToolRegistry(((ToolSpec(name, name, {}), handler),))


def _limits(chat_seconds: float) -> RunLimits:
    return RunLimits(
        chat_seconds=chat_seconds,
        scheduled_seconds=chat_seconds,
        tidy_seconds=5,
        text_job_seconds=5,
        scheduled_concurrency=2,
        advance_retry_seconds=(1.0,),
    )


def test_the_watchdog_pauses_while_held_and_the_ceiling_ends_the_run() -> None:
    """Task 597 lead decision: pause the watchdog, 60-minute hold ceiling."""

    async def main() -> None:
        control = _board()
        ended: list[tuple[float, str]] = []

        async def end(run_id: str, error: Error) -> Literal["stopped"]:
            ended.append((asyncio.get_running_loop().time(), error.code))
            return "stopped"

        watchdogs = RunWatchdogs(_limits(30), end, control, hold_ceiling_seconds=600)
        watchdogs.arm(RUN.run_id, "chat")
        control.take_over(RUN.run_id, "phone")
        await asyncio.sleep(100)  # held past the 30 s limit: no timeout
        assert ended == []
        control.hand_back(RUN.run_id, "phone")
        await asyncio.sleep(100)
        # The remaining 30 s ran from the hand-back, not from the start.
        assert ended == [(130.0, "timed_out")]

        # A hold past the ceiling ends as owner_hold_expired, counted from
        # when the hold began, even if the watchdog armed later.
        ended.clear()
        watchdogs = RunWatchdogs(_limits(30), end, control, hold_ceiling_seconds=60)
        control.take_over(OTHER.run_id, "phone")
        await asyncio.sleep(30)
        watchdogs.arm(OTHER.run_id, "chat")
        await asyncio.sleep(100)
        assert ended == [(260.0, "owner_hold_expired")]

    run_on_virtual_clock(main())


def test_the_ceiling_frees_a_waiting_call_without_running_it() -> None:
    """Task 597: stop or watchdog during a wait never runs the tool."""

    async def main() -> None:
        control = _board()
        calls: list[str] = []

        async def end(run_id: str, error: Error) -> Literal["stopped"]:
            assert error.code == "owner_hold_expired"
            control.forget(run_id)  # the stop path's close_run
            return "stopped"

        watchdogs = RunWatchdogs(_limits(30), end, control, hold_ceiling_seconds=20)
        control.take_over(RUN.run_id, "phone")
        watchdogs.arm(RUN.run_id, "chat")
        result = await dispatch_tool(
            RUN, _registry(calls, "browser_act"), "browser_act", {}, control
        )
        assert result.text.startswith("This run has ended")
        assert calls == []
        assert asyncio.get_running_loop().time() == 20

    run_on_virtual_clock(main())
