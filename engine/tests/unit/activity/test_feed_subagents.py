"""Unit tests: an activity row for a run that started sub-agents (task 547)."""

from maxd.activity import activity_items
from maxd.activity.actions import NON_ACTION_TOOLS, TOOL_ACTION_KINDS, action_kinds
from maxd.json_types import JsonObject
from maxd.store.runs import Run, RunEvent


def _event(event_id: int, data: JsonObject) -> RunEvent:
    return RunEvent(event_id, "a", str(data["type"]), data, "2026-12-14T01:00:00+00:00")


def _call(event_id: int, name: str, agent: int = 0) -> RunEvent:
    data: JsonObject = {"type": "tool_call", "id": f"c{event_id}", "name": name}
    if agent:
        data["agent"] = agent
        data["depth"] = 1
    return _event(event_id, data)


def _row(status: str, events: list[RunEvent]):
    run = Run("a", "conv-a", status, "2026-12-14T01:00:00+00:00", None)
    [item] = activity_items([run], events, {"a": "compare two shops"}, {}, {}, None)
    return item


def test_a_sub_agent_start_is_no_action_and_its_tools_are() -> None:
    events = [
        _call(1, "subagent"),
        _call(2, "subagent"),
        _call(3, "browser_navigate", agent=1),
        _call(4, "memory_recall", agent=2),
        _event(5, {"type": "done"}),
    ]
    item = _row("done", events)
    assert item.actions == ("browsed_web", "read_memory")
    assert item.subagents == 2


def test_a_running_row_counts_the_sub_agents_started_so_far() -> None:
    item = _row("running", [_call(1, "subagent")])
    assert item.state == "running"
    assert item.subagents == 1
    # Only a start so far: nothing done yet that a row could name.
    assert item.actions == ()


def test_a_run_without_sub_agents_counts_none() -> None:
    assert _row("done", [_call(1, "goal_list"), _event(2, {"type": "done"})]).subagents == 0


def test_the_sub_agent_start_has_no_action_kind_of_its_own() -> None:
    # find_help (task 619) is a lookup of tool descriptions, also no action.
    assert {"subagent", "find_help"} == NON_ACTION_TOOLS
    assert "subagent" not in TOOL_ACTION_KINDS
    assert action_kinds(["subagent"]) == ("replied",)
    assert action_kinds(["find_help"]) == ("replied",)


def test_a_stored_tool_name_with_no_kind_is_skipped_not_raised_on() -> None:
    """Found in review 529 r1: one stored ``tool_call`` named ``Bash`` made
    ``action_kinds`` raise ``KeyError``, and the whole activity feed with it."""
    assert action_kinds(["Bash", "browser_navigate", "ToolSearch"]) == ("browsed_web",)
    assert action_kinds(["Bash"]) == ("replied",)
    item = _row("done", [_call(1, "Bash", agent=1), _event(2, {"type": "done"})])
    assert item.actions == ("replied",)
