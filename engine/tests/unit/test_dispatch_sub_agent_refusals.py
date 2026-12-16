"""Unit tests: what a max-worker may not do, and how its refusals are recorded (task 547).

Split from ``test_dispatch_sub_agents.py`` to keep each file short.
"""

import asyncio

from maxd.agent.run_context import ConversationTaint, RunActivity, RunContext
from maxd.agent.tools.dispatch import (
    UNTRACED_AGENT_REFUSAL,
    dispatch_tool,
)
from maxd.agent.tools.refusal_recording import recording_refusals
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.live.handoff import OwnerControl
from maxd.step_refused import StepRefusal, StepRefused
from maxd.tool_steps import ToolStepEvent


def _run(steps: list[ToolStepEvent], refused: list[StepRefused] | None = None) -> RunContext:
    activity = RunActivity(step_sink=steps.append)
    if refused is not None:
        activity.refusal_sink = refused.append
    return RunContext("run-1", "ask_risky", None, "chat-1", ConversationTaint(False), activity)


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
    # goal_update_progress and browser_action_save too (found in review 529 r4, L1).
    for tool in ("schedule_create", "goal_create", "goal_update_progress", "browser_action_save"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
        result = asyncio.run(
            dispatch_tool(run, _registry(tool, called), tool, {}, OwnerControl(), "worker-call")
        )
        assert result.is_error and result.text.startswith("Only Max")
        assert called == []


def test_the_main_agent_still_creates_schedules_and_goals() -> None:
    for tool in ("schedule_create", "goal_create"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("main-call", 0, 0)
        result = asyncio.run(
            dispatch_tool(run, _registry(tool, called), tool, {}, OwnerControl(), "main-call")
        )
        assert result == ToolResult("ok", False)
        assert called == [tool]


def test_only_the_main_agent_may_generate_images_for_the_reply() -> None:
    """Found in review 529 r5 (task 638): only Max may attach generated images."""
    called: list[str] = []
    refused: list[StepRefused] = []
    run = _run([], refused)
    run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
    run.activity.note_call_agent("main-call", 0, 0)
    registry = _registry("generate_image", called)
    denied = asyncio.run(
        dispatch_tool(run, registry, "generate_image", {}, OwnerControl(), "worker-call")
    )
    assert denied.is_error and "report" in denied.text
    assert called == []
    assert refused == [StepRefused("generate_image", StepRefusal("hard_denied"))]

    result = asyncio.run(
        dispatch_tool(run, registry, "generate_image", {}, OwnerControl(), "main-call")
    )
    assert result == ToolResult("ok", False)
    assert called == ["generate_image"]


def test_a_sub_agent_refusal_is_recorded_as_a_refused_step() -> None:
    """Found in the review of the round-3 merge (task 387): dispatch's sub-agent refusals
    recorded ``failed/tool_error`` steps and no ``step_refused`` event, so the owner's
    trail showed a refused step as a broken tool."""
    steps: list[ToolStepEvent] = []
    refused: list[StepRefused] = []
    run = _run(steps, refused)
    run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
    result = asyncio.run(
        dispatch_tool(
            run, _registry("memory_edit", []), "memory_edit", {}, OwnerControl(), "worker-call"
        )
    )
    assert result.is_error and result.text.startswith("Only Max")
    assert [(step.tool, step.outcome, step.reason, step.agent) for step in steps] == [
        ("memory_edit", "denied", "hard_denied", 1)
    ]
    assert refused == [StepRefused("memory_edit", StepRefusal("hard_denied"))]
    # A card the worker tried records no step (cards never do), and its refusal shares
    # the one event this distinct refusal already recorded.
    asyncio.run(
        dispatch_tool(
            run, _registry("present_items", []), "present_items", {}, OwnerControl(), "worker-call"
        )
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
        result = asyncio.run(
            dispatch_tool(run, registry, "browser_navigate", {}, OwnerControl(), call_id)
        )
        assert result.text == UNTRACED_AGENT_REFUSAL
    assert [(step.outcome, step.reason) for step in steps] == [("denied", "hard_denied")] * 2
    assert refused == [StepRefused("browser_navigate", StepRefusal("hard_denied"))]


def test_a_call_without_a_provider_id_is_refused_in_a_run_with_sub_agents() -> None:
    """Found in review 529 r4 (M1): a call with no ``claudecode/toolUseId`` counted as the
    main agent's, so a CLI that stopped sending the id would let a worker draw cards,
    write memory and take owner steering. A run that may start sub-agents now refuses it."""
    called: list[str] = []
    run = _run([])
    run.activity.sub_agents = True
    result = asyncio.run(
        dispatch_tool(run, _registry("present_items", called), "present_items", {}, OwnerControl())
    )
    assert result.is_error and result.text == UNTRACED_AGENT_REFUSAL
    assert called == []
    assert not run.activity.made_by_main_agent(None)


def test_a_call_without_a_provider_id_still_runs_without_sub_agents() -> None:
    """A run with no sub-agents (Go's in-process tools, a skill run) has only the main agent."""
    called: list[str] = []
    run = _run([])
    result = asyncio.run(
        dispatch_tool(run, _registry("present_items", called), "present_items", {}, OwnerControl())
    )
    assert result == ToolResult("ok", False)
    assert run.activity.made_by_main_agent(None)


def test_one_refusal_key_records_once_across_both_recorders() -> None:
    """Found in review 529 r4 (L2): the registry wrapper and dispatch kept separate
    once-per-run key sets, so a refused ``sudo`` and a worker's refused memory write
    recorded two identical ``step_refused`` events and the owner saw two cards."""
    refused: list[StepRefused] = []

    async def sudo(run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        return ToolResult("sudo is refused", True, refusal=StepRefusal("hard_denied"))

    registry = recording_refusals(
        ToolRegistry(
            [
                (ToolSpec("shell_run", "", {"type": "object"}), sudo),
                (ToolSpec("memory_edit", "", {"type": "object"}), sudo),
            ]
        ),
        lambda _run_id, event: refused.append(event),
    )
    run = _run([], refused)
    run.activity.note_call_agent("main-call", 0, 0)
    run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
    asyncio.run(dispatch_tool(run, registry, "shell_run", {}, OwnerControl(), "main-call"))
    asyncio.run(dispatch_tool(run, registry, "memory_edit", {}, OwnerControl(), "worker-call"))
    assert refused == [StepRefused("shell_run", StepRefusal("hard_denied"))]
