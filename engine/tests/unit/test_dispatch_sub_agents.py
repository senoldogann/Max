"""Unit tests: what the shared dispatch does with a sub-agent's call (task 547).

A sub-agent's call is told from the main agent's by the provider's call id the run's
stream named (``RunActivity.note_call_agent``).
"""

import asyncio
from contextlib import suppress

from maxd.agent.run_context import RunActivity, RunContext
from maxd.agent.tools.dispatch import SUB_AGENT_ITEM_REFUSAL, dispatch_tool
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.tool_steps import ToolStepEvent
from support.waits import HANG_GUARD_SECONDS


def _run(steps: list[ToolStepEvent]) -> RunContext:
    return RunContext("run-1", "ask_risky", None, "chat-1", RunActivity(step_sink=steps.append))


def _registry(name: str, called: list[str], ran: asyncio.Event | None = None) -> ToolRegistry:
    async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        called.append(name)
        if ran is not None:
            ran.set()
        return ToolResult("ok", False)

    return ToolRegistry([(ToolSpec(name, "", {"type": "object"}), handler)])


def test_a_sub_agent_cannot_draw_a_card_ask_or_request_a_secret() -> None:
    """Found in review 529 r1: a sub-agent reading a hostile page could call an item tool
    itself, and its words reached the owner without passing Max's review."""
    for tool in ("present_items", "present_page", "ask_owner", "request_secret"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("sub-call", 1, 1)
        result = asyncio.run(dispatch_tool(run, _registry(tool, called), tool, {}, "sub-call"))
        assert result == ToolResult(SUB_AGENT_ITEM_REFUSAL, True)
        assert called == []


def test_the_main_agent_still_draws_its_cards() -> None:
    called: list[str] = []
    run = _run([])
    run.activity.note_call_agent("main-call", 0, 0)
    registry = _registry("present_items", called)
    result = asyncio.run(dispatch_tool(run, registry, "present_items", {}, "main-call"))
    assert result == ToolResult("ok", False)
    # A client that sends no call id is the main agent too.
    unnamed = asyncio.run(dispatch_tool(run, registry, "present_items", {}))
    assert unnamed == ToolResult("ok", False)
    assert called == ["present_items", "present_items"]


def test_a_stop_during_the_agent_wait_still_records_the_step_of_a_call_that_ran() -> None:
    """Found in review 529 r1: a stop that cancelled the wait for the stream to name the
    call's agent left the ``finally`` before the step was recorded, so an action that was
    taken had no ``tool_step``."""
    steps: list[ToolStepEvent] = []
    called: list[str] = []
    asyncio.run(_stop_during_the_wait(_run(steps), called))
    assert called == ["browser_navigate"]
    assert [(step.tool, step.outcome) for step in steps] == [("browser_navigate", "ok")]


async def _stop_during_the_wait(run: RunContext, called: list[str]) -> None:
    """Run a call the stream never names, and stop it once it waits for its agent."""
    ran = asyncio.Event()
    registry = _registry("browser_navigate", called, ran)
    arguments: JsonObject = {"url": "https://example.com/"}
    task = asyncio.create_task(
        dispatch_tool(run, registry, "browser_navigate", arguments, "unnamed")
    )
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await ran.wait()
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
