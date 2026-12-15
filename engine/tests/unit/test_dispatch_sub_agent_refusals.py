"""Unit tests: what a max-worker may not do, and how its refusals are recorded (task 547).

Split from ``test_dispatch_sub_agents.py`` to keep each file short.
"""

import asyncio

from maxd.agent.run_context import RunActivity, RunContext
from maxd.agent.tools.dispatch import (
    UNTRACED_AGENT_REFUSAL,
    dispatch_tool,
)
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.step_refused import StepRefusal, StepRefused
from maxd.tool_steps import ToolStepEvent


def _run(steps: list[ToolStepEvent], refused: list[StepRefused] | None = None) -> RunContext:
    activity = RunActivity(step_sink=steps.append)
    if refused is not None:
        activity.refusal_sink = refused.append
    return RunContext("run-1", "ask_risky", None, "chat-1", activity)


def _registry(name: str, called: list[str]) -> ToolRegistry:
    async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        called.append(name)
        return ToolResult("ok", False)

    return ToolRegistry([(ToolSpec(name, "", {"type": "object"}), handler)])


def test_a_max_worker_cannot_create_a_schedule_or_a_goal() -> None:
    """Found in review 529 r3 (R3 residual): a worker reading untrusted text could create
    a schedule, whose prompt later runs as the main agent, so it could raise its own
    power; only Max creates schedules and goals, after reviewing the worker's report."""
    for tool in ("schedule_create", "goal_create"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
        result = asyncio.run(dispatch_tool(run, _registry(tool, called), tool, {}, "worker-call"))
        assert result.is_error and result.text.startswith("Only Max")
        assert called == []


def test_the_main_agent_still_creates_schedules_and_goals() -> None:
    for tool in ("schedule_create", "goal_create"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("main-call", 0, 0)
        result = asyncio.run(dispatch_tool(run, _registry(tool, called), tool, {}, "main-call"))
        assert result == ToolResult("ok", False)
        assert called == [tool]


def test_a_sub_agent_refusal_is_recorded_as_a_refused_step() -> None:
    """Found in the review of the round-3 merge (task 387): dispatch's sub-agent refusals
    recorded ``failed/tool_error`` steps and no ``step_refused`` event, so the owner's
    trail showed a refused step as a broken tool."""
    steps: list[ToolStepEvent] = []
    refused: list[StepRefused] = []
    run = _run(steps, refused)
    run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
    result = asyncio.run(
        dispatch_tool(run, _registry("memory_edit", []), "memory_edit", {}, "worker-call")
    )
    assert result.is_error and result.text.startswith("Only Max")
    assert [(step.tool, step.outcome, step.reason, step.agent) for step in steps] == [
        ("memory_edit", "denied", "hard_denied", 1)
    ]
    assert refused == [StepRefused("memory_edit", StepRefusal("hard_denied"))]
    # A card the worker tried records no step (cards never do), and its refusal shares
    # the one event this distinct refusal already recorded.
    asyncio.run(
        dispatch_tool(run, _registry("present_items", []), "present_items", {}, "worker-call")
    )
    assert len(steps) == 1


def test_an_untraced_call_is_recorded_as_a_refused_step_once_per_run() -> None:
    """Task 387 records one ``step_refused`` event per distinct refusal in a run, so a
    model retrying a refused call leaves one event, not one per retry."""
    steps: list[ToolStepEvent] = []
    refused: list[StepRefused] = []
    run = _run(steps, refused)
    run.activity.close_stream()
    registry = _registry("browser_navigate", [])
    for call_id in ("a", "b"):
        result = asyncio.run(dispatch_tool(run, registry, "browser_navigate", {}, call_id))
        assert result.text == UNTRACED_AGENT_REFUSAL
    assert [(step.outcome, step.reason) for step in steps] == [("denied", "hard_denied")] * 2
    assert refused == [StepRefused("browser_navigate", StepRefusal("hard_denied"))]
