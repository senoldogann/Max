"""Unit tests: sub-agent fields on run events and steps (task 547)."""

import asyncio

import pytest

from maxd.agent.run_context import RunActivity
from maxd.json_types import JsonValue
from maxd.providers.base import ToolCall, Usage
from maxd.providers.events import event_from_dict, event_to_dict
from maxd.tool_steps import (
    ToolStepEvent,
    note_step_call,
    stream_step,
    tool_step_from_dict,
    tool_step_to_dict,
)


def test_a_main_agent_call_keeps_its_old_shape() -> None:
    assert event_to_dict(ToolCall("c1", "goal_list")) == {
        "type": "tool_call",
        "id": "c1",
        "name": "goal_list",
    }
    assert event_to_dict(Usage(3, 4)) == {"type": "usage", "input_tokens": 3, "output_tokens": 4}


def test_sub_agent_calls_and_usage_round_trip_with_their_agent() -> None:
    call = ToolCall("c1", "browser_navigate", '{"url": "x"}', agent=2, depth=1)
    data = event_to_dict(call)
    assert (data["agent"], data["depth"]) == (2, 1)
    assert event_from_dict(data) == call
    usage = Usage(10, 2, agent=2, depth=1)
    assert event_from_dict(event_to_dict(usage)) == usage


@pytest.mark.parametrize("value", [-1, True, "1"])
def test_a_stored_agent_must_be_a_non_negative_integer(value: JsonValue) -> None:
    with pytest.raises(ValueError, match="agent"):
        event_from_dict({"type": "tool_call", "id": "c", "name": "n", "agent": value})


def test_a_sub_agent_start_step_names_the_agent_that_started_it() -> None:
    step = stream_step("c1", "subagent", "2026-12-14T00:00:00+00:00", agent=1, depth=1)
    assert (step.kind, step.outcome, step.duration_ms, step.target) == (
        "subagent_start",
        "unknown",
        None,
        None,
    )
    assert tool_step_from_dict(tool_step_to_dict(step)) == step


def _step() -> ToolStepEvent:
    return stream_step("s", "web_search", "2026-12-14T00:00:00+00:00")


def test_a_step_recorded_inside_a_sub_agent_call_is_stamped_with_that_agent() -> None:
    recorded: list[ToolStepEvent] = []
    activity = RunActivity(step_sink=recorded.append)
    activity.note_call_agent("toolu_1", 3, 2)

    async def inside_call(call_id: str | None) -> None:
        note_step_call(call_id)
        activity.record_step(_step())

    async def calls() -> None:
        # Each call runs in its own task, as MCP requests do.
        await asyncio.create_task(inside_call("toolu_1"))
        await asyncio.create_task(inside_call("unknown"))
        await asyncio.create_task(inside_call(None))

    asyncio.run(calls())
    assert [(step.agent, step.depth) for step in recorded] == [(3, 2), (0, 0), (0, 0)]


def test_waiting_for_a_call_the_stream_names_late_returns_once_it_does() -> None:
    activity = RunActivity()

    async def scenario() -> tuple[int, int] | None:
        waiting = asyncio.create_task(activity.wait_for_call("late", 30))
        await asyncio.sleep(0)
        activity.note_call_agent("late", 1, 1)
        await waiting
        return activity.agent_of("late")

    assert asyncio.run(scenario()) == (1, 1)


def test_waiting_for_a_call_the_stream_never_names_gives_up() -> None:
    activity = RunActivity()
    asyncio.run(activity.wait_for_call("never", 0.01))
    assert activity.agent_of("never") is None
