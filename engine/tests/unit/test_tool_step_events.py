"""Unit tests for a tool step's outcome, recording and wire form (task 548).

The kind table and the target allowlist live in ``test_tool_steps``;
here the step itself is built, recorded for an approval wait, and read
back from its persisted JSON.
"""

from typing import cast

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import ToolTarget
from maxd.api.responses import ToolStepEventOut, run_event_from_json
from maxd.approvals.types import ApprovalResolution
from maxd.json_types import JsonObject
from maxd.providers.events import event_from_dict, event_to_dict
from maxd.tool_step_targets import (
    call_step,
    record_approval_step,
    record_cancelled_approval_step,
)
from maxd.tool_steps import (
    ToolStepCounts,
    ToolStepEvent,
    approval_step,
    tool_step_from_dict,
    tool_step_to_dict,
)


def test_a_call_step_carries_no_content() -> None:
    step = call_step(
        "browser_navigate",
        {"url": "https://example.com/private?token=secret"},
        outcome="ok",
        reason=None,
        started_at="2026-12-14T00:00:00+00:00",
        duration_ms=12,
    )
    assert step is not None
    assert (step.kind, step.tool, step.target) == ("page_open", "browser_navigate", "example.com")
    assert (step.agent, step.depth, step.duration_ms) == (0, 0, 12)
    assert "secret" not in str(tool_step_to_dict(step))


def test_an_answer_tool_records_no_step() -> None:
    assert (
        call_step(
            "present_items",
            {"items": []},
            outcome="ok",
            reason=None,
            started_at="2026-12-14T00:00:00+00:00",
            duration_ms=1,
        )
        is None
    )


def test_an_approval_step_carries_the_decision() -> None:
    step = approval_step(
        "browser_act",
        target=None,
        outcome="denied",
        reason="owner_denied",
        started_at="2026-12-14T00:00:00+00:00",
        duration_ms=5000,
    )
    assert (step.kind, step.tool, step.outcome, step.reason) == (
        "approval_ask",
        "browser_act",
        "denied",
        "owner_denied",
    )


def _search_step(call_id: str, started_at: str) -> ToolStepEvent:
    """A step with no target, outcome ``unknown`` and no duration: the sparsest valid one."""
    return ToolStepEvent(
        call_id=call_id,
        kind="web_search",
        tool="web_search",
        target=None,
        outcome="unknown",
        reason=None,
        started_at=started_at,
        duration_ms=None,
    )


def _recorded(status: str | None) -> ToolStepEvent:
    run = RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
    steps: list[ToolStepEvent] = []
    run.activity.step_sink = steps.append
    record_approval_step(
        run,
        "browser_navigate",
        ToolTarget("https://example.com/private", "navigate"),
        cast("ApprovalResolution | None", status),
        "2026-12-14T00:00:00+00:00",
        0.0,
    )
    [step] = steps
    return step


@pytest.mark.parametrize(
    ("status", "outcome", "reason"),
    [
        ("allowed", "ok", None),
        ("denied", "denied", "owner_denied"),
        ("expired", "timed_out", "approval_expired"),
        (None, "stopped", "run_ended"),
    ],
)
def test_a_recorded_approval_wait(status: str | None, outcome: str, reason: str | None) -> None:
    step = _recorded(status)
    assert (step.kind, step.target, step.outcome, step.reason) == (
        "approval_ask",
        "example.com",
        outcome,
        reason,
    )


def test_a_cancelled_approval_wait_records_stopped() -> None:
    run = RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
    steps: list[ToolStepEvent] = []
    run.activity.step_sink = steps.append
    record_cancelled_approval_step(
        run, "desktop_act", ToolTarget("", "click", name="Secret label"), "2026-12-14", 0.0
    )
    [step] = steps
    assert (step.outcome, step.reason, step.target) == ("stopped", "run_ended", None)


def test_a_step_round_trips_through_the_run_event_json() -> None:
    step = ToolStepEvent(
        call_id="call-1",
        kind="page_act",
        tool="browser_upload",
        target="report.pdf",
        outcome="ok",
        reason=None,
        started_at="2026-12-14T00:00:00+00:00",
        duration_ms=42,
        counts=ToolStepCounts(files=1),
    )
    data = event_to_dict(step)
    assert data == {
        "type": "tool_step",
        "call_id": "call-1",
        "agent": 0,
        "depth": 0,
        "kind": "page_act",
        "tool": "browser_upload",
        "target": "report.pdf",
        "outcome": "ok",
        "reason": None,
        "counts": {"files": 1},
        "started_at": "2026-12-14T00:00:00+00:00",
        "duration_ms": 42,
    }
    assert event_from_dict(data) == step


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "teleport"},
        {"outcome": "maybe"},
        {"reason": "because"},
        {"agent": True},
        {"depth": -1},
        {"duration_ms": -5},
        {"duration_ms": "12"},
        {"counts": {"files": -1}},
        {"counts": {"files": True}},
        {"counts": []},
        {"call_id": ""},
        {"target": 3},
        {"error_code": "free text"},
        {"error_code": 7},
    ],
)
def test_a_malformed_stored_step_fails(change: dict[str, object]) -> None:
    data = tool_step_to_dict(_search_step("call-1", "2026-12-14T00:00:00+00:00"))
    data.update(cast(JsonObject, change))
    with pytest.raises(ValueError):
        tool_step_from_dict(data)


def test_the_wire_model_omits_empty_counts() -> None:
    event = run_event_from_json(tool_step_to_dict(_search_step("c1", "2026-12-14")))
    assert isinstance(event, ToolStepEventOut)
    assert event.model_dump()["counts"] == {}
    assert event.model_dump()["duration_ms"] is None


def test_a_failed_step_round_trips_its_bounded_error_code_without_content() -> None:
    step = call_step(
        "web_search",
        {"query": "owner private search"},
        outcome="failed",
        reason="tool_error",
        started_at="2026-12-14T00:00:00+00:00",
        duration_ms=12,
        error_code="bot_check",
    )
    assert step is not None
    data = event_to_dict(step)
    assert data["error_code"] == "bot_check"
    assert "private search" not in str(data)
    assert event_from_dict(data) == step


def test_a_flight_search_approval_step_names_the_kiwi_host() -> None:
    """Found in review-563 (task 616): the Ask step of a flight search had no
    target, while the contract says its steps name mcp.kiwi.com."""
    run = RunContext("run-1", "full_auto", None, "fixture-chat", ConversationTaint(False))
    steps: list[ToolStepEvent] = []
    run.activity.step_sink = steps.append
    record_approval_step(
        run,
        "flight_search",
        ToolTarget("https://mcp.kiwi.com", "look"),
        "allowed",
        "2026-12-14T00:00:00+00:00",
        0.0,
    )
    [step] = steps
    assert (step.kind, step.tool, step.target) == ("approval_ask", "flight_search", "mcp.kiwi.com")
