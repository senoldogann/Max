"""Unit tests: what the shared dispatch does with a sub-agent's call (task 547).

A sub-agent's call is told from the main agent's by the provider's call id the run's
stream named (``RunActivity.note_call_agent``).
"""

import asyncio
from contextlib import suppress

from maxd.agent.run_context import RunActivity, RunContext
from maxd.agent.tools.dispatch import (
    FOREIGN_AGENT_REFUSAL,
    SUB_AGENT_ITEM_REFUSAL,
    SUB_AGENT_MEMORY_REFUSAL,
    UNTRACED_AGENT_REFUSAL,
    dispatch_tool,
)
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.tool_steps import ToolStepEvent


def _run(steps: list[ToolStepEvent]) -> RunContext:
    return RunContext("run-1", "ask_risky", None, "chat-1", RunActivity(step_sink=steps.append))


def _registry(name: str, called: list[str]) -> ToolRegistry:
    async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        called.append(name)
        return ToolResult("ok", False)

    return ToolRegistry([(ToolSpec(name, "", {"type": "object"}), handler)])


def test_a_sub_agent_cannot_draw_a_card_ask_or_request_a_secret() -> None:
    """Found in review 529 r1: a sub-agent reading a hostile page could call an item tool
    itself, and its words reached the owner without passing Max's review."""
    for tool in ("present_items", "present_page", "ask_owner", "request_secret"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("sub-call", 1, 1, "max-worker")
        result = asyncio.run(dispatch_tool(run, _registry(tool, called), tool, {}, "sub-call"))
        assert result == ToolResult(SUB_AGENT_ITEM_REFUSAL, True)
        assert called == []


def test_a_call_the_stream_never_names_is_refused() -> None:
    """Found in review 529 r2: a nested max-worker's stream lines never arrive, so its
    calls looked like the main agent's after the 250 ms wait and drew cards through
    Max; every call with a provider id the stream never names is now refused."""
    for tool in ("present_items", "browser_navigate", "memory_edit"):
        called: list[str] = []
        result = asyncio.run(
            dispatch_tool(_run([]), _registry(tool, called), tool, {}, "never-named")
        )
        assert result == ToolResult(UNTRACED_AGENT_REFUSAL, True)
        assert called == []


def test_a_foreign_sub_agent_type_cannot_use_any_max_tool() -> None:
    """Found in review 529 r2: a future or renamed CLI agent type would otherwise run on
    its own prompt with Max's tools; the stream's type is checked at Max's layer, so the
    CLI's deny-list is no longer the only guard."""
    for tool in ("browser_navigate", "goal_list", "present_items", "memory_write"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("foreign-call", 1, 1, "researcher")
        result = asyncio.run(dispatch_tool(run, _registry(tool, called), tool, {}, "foreign-call"))
        assert result.is_error and result.text in {
            FOREIGN_AGENT_REFUSAL,
            SUB_AGENT_ITEM_REFUSAL,
            SUB_AGENT_MEMORY_REFUSAL,
        }
        assert called == []


def test_a_max_worker_cannot_change_memory_or_soul() -> None:
    """Found in review 529 r2: a worker reading untrusted text could write memory, and
    nothing in its prompt made it report the change; only Max saves memory."""
    for tool in ("memory_edit", "memory_append", "memory_write"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("memory-call", 1, 1, "max-worker")
        result = asyncio.run(dispatch_tool(run, _registry(tool, called), tool, {}, "memory-call"))
        assert result == ToolResult(SUB_AGENT_MEMORY_REFUSAL, True)
        assert called == []


def test_a_max_worker_still_uses_the_other_tools() -> None:
    """Review 529 r2 refuses only what a worker must not do: its other Max tools still run."""
    called: list[str] = []
    run = _run([])
    run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
    result = asyncio.run(
        dispatch_tool(
            run, _registry("browser_navigate", called), "browser_navigate", {}, "worker-call"
        )
    )
    assert result == ToolResult("ok", False)
    assert called == ["browser_navigate"]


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


def test_a_stop_during_the_agent_wait_still_records_the_step_of_a_refused_call() -> None:
    """Found in review 529 r1: a stop that cancelled the wait for the stream to name the
    call's agent left the ``finally`` before the step was recorded, so a call that was
    stopped had no ``tool_step``. Since review 529 r2 that call is refused before it
    runs, and its stopped step is still recorded."""
    steps: list[ToolStepEvent] = []
    called: list[str] = []
    asyncio.run(_stop_during_the_wait(_run(steps), called))
    assert called == []
    assert [(step.tool, step.outcome) for step in steps] == [("browser_navigate", "stopped")]


async def _stop_during_the_wait(run: RunContext, called: list[str]) -> None:
    """Start a call the stream never names, and stop it while it waits for its agent."""
    registry = _registry("browser_navigate", called)
    arguments: JsonObject = {"url": "https://example.com/"}
    task = asyncio.create_task(
        dispatch_tool(run, registry, "browser_navigate", arguments, "unnamed")
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
