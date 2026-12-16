"""The step_refused refusal, event and recording wrapper (task 387).

Found by task 367 part 2a: a step refused before any card left no trace
the owner could see. These pin the wrapper's grain and failure mode,
the native hard deny's typed subclass, the event's round trip, and the
activity row's refusal field; the integration file drives the same
refusals through the real gate, broker and tools.
"""

import asyncio
import logging
import sqlite3
from pathlib import Path

import pytest

from maxd.activity import activity_items
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.gate import GateDecision
from maxd.agent.tools.refusal_recording import recording_refusals
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.approvals.types import ApprovalTitleArgs
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopRefusal
from maxd.json_types import JsonObject as EventData
from maxd.providers.events import event_from_dict, event_to_dict
from maxd.step_refused import StepRefusal, StepRefused
from maxd.store.runs import Run, RunEvent


def _run() -> RunContext:
    return RunContext("run-1", "full_auto", None, "conv-1", ConversationTaint(False))


def _registry(result: ToolResult) -> ToolRegistry:
    async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
        return result

    return ToolRegistry(((ToolSpec("memory_write", "write", {}), handler),))


def _refused() -> ToolResult:
    return ToolResult(
        "Blocked by permissions: memory. Do not retry this or an equivalent action.",
        True,
        refusal=StepRefusal(
            "blocked_by_policy",
            ("memory",),
            "memory_edit",
            ApprovalTitleArgs(file="MEMORY.md", control="page text", goal="owner text"),
        ),
    )


def test_title_args_drop_control_and_goal_text() -> None:
    """No private text: the control and goal names never enter a refusal."""
    refusal = _refused().refusal
    assert refusal is not None
    assert refusal.title_args.control == ""
    assert refusal.title_args.goal == ""
    assert refusal.title_args.file == "MEMORY.md"


def test_wrapper_records_each_distinct_refusal_once_per_run() -> None:
    recorded: list[tuple[str, StepRefused]] = []
    registry = recording_refusals(
        _registry(_refused()), lambda run_id, event: recorded.append((run_id, event))
    )

    async def scenario() -> None:
        # One run's calls share its RunContext, which holds its recorded keys
        # (review 529 r4, L2).
        run = _run()
        for _ in range(50):
            result = await registry.call(run, "memory_write", {})
            assert result.is_error
        # Another run records its own event for the same refusal key.
        other = RunContext("run-2", "full_auto", None, "conv-1", ConversationTaint(False))
        await registry.call(other, "memory_write", {})

    asyncio.run(scenario())
    assert [run_id for run_id, _ in recorded] == ["run-1", "run-2"]
    assert recorded[0][1].tool == "memory_write"
    assert recorded[0][1].refusal.reason == "blocked_by_policy"


def test_failed_event_write_still_refuses_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    attempts: list[str] = []

    def sink(run_id: str, event: StepRefused) -> None:
        attempts.append(run_id)
        raise sqlite3.OperationalError("database is locked")

    registry = recording_refusals(_registry(_refused()), sink)

    async def scenario() -> ToolResult:
        return await registry.call(_run(), "memory_write", {})

    with caplog.at_level(logging.ERROR, logger="maxd.agent.tools.refusal_recording"):
        result = asyncio.run(scenario())
    assert result.is_error
    assert "Blocked by permissions: memory" in result.text
    [record] = [item for item in caplog.records if item.message == "step_refused_write_failed"]
    assert record.levelno == logging.ERROR
    assert record.run_id == "run-1"  # type: ignore[attr-defined]
    assert record.reason == "blocked_by_policy"  # type: ignore[attr-defined]
    assert "database is locked" in record.error  # type: ignore[attr-defined]
    # The key was not remembered: a retry tries to record it again.
    with caplog.at_level(logging.ERROR, logger="maxd.agent.tools.refusal_recording"):
        asyncio.run(scenario())
    assert attempts == ["run-1", "run-1"]


def test_ordinary_failure_records_nothing() -> None:
    recorded: list[tuple[str, StepRefused]] = []
    registry = recording_refusals(
        _registry(ToolResult("The page could not be read.", True)),
        lambda run_id, event: recorded.append((run_id, event)),
    )
    asyncio.run(registry.call(_run(), "memory_write", {}))
    assert recorded == []


def test_gate_decision_carries_the_refusal_on_the_result() -> None:
    refusal = StepRefusal("hard_denied", ("desktop_control",), "desktop_control_app")
    decision = GateDecision(False, "Max cannot control itself.", step_refusal=refusal)
    result = decision.refused_result("denied")
    assert result is not None and result.is_error and result.refusal == refusal
    # A card the owner denied carries no refusal: the card says Denied.
    denied = GateDecision(False, "The owner did not approve this.")
    denied_result = denied.refused_result("denied")
    assert denied_result is not None and denied_result.refusal is None
    # A run that ended mid-dispatch records no event either.
    ended = GateDecision(True, live=lambda: False)
    ended_result = ended.refused_result("denied")
    assert ended_result is not None and ended_result.refusal is None
    assert GateDecision(True, live=lambda: True).refused_result("denied") is None


def test_mac_hard_denies_raise_the_typed_subclass(tmp_path: Path) -> None:
    driver = MacDriver(tmp_path)
    # Focusing Max itself or a protected app refuses before any native
    # interface is touched, on every platform.
    with pytest.raises(DesktopRefusal) as self_control:
        driver.focus("dev.senoldogan.max")
    assert self_control.value.refusal.reason == "hard_denied"
    assert self_control.value.refusal.title_args.app == "dev.senoldogan.max"
    with pytest.raises(DesktopRefusal) as protected:
        driver.focus("com.apple.Passwords")
    assert protected.value.refusal.reason == "hard_denied"
    assert protected.value.refusal.categories == ("desktop_control",)


def test_step_refused_event_round_trips() -> None:
    event = StepRefused(
        "browser_act",
        StepRefusal(
            "blocked_by_policy",
            ("web_browsing", "send"),
            "browser_use_control",
            ApprovalTitleArgs(site="mail.example"),
        ),
    )
    data = event_to_dict(event)
    assert data == {
        "type": "step_refused",
        "tool": "browser_act",
        "reason": "blocked_by_policy",
        "categories": ["web_browsing", "send"],
        "title_key": "browser_use_control",
        "title_args": {"site": "mail.example", "app": "", "control": "", "goal": "", "file": ""},
    }
    assert event_from_dict(data) == event
    with pytest.raises(ValueError, match="invalid persisted enum token"):
        event_from_dict({**data, "reason": "free text"})


def test_activity_row_carries_the_last_refusal() -> None:
    run = Run(
        id="a",
        conversation_id="conv-a",
        status="done",
        created_at="2026-12-10T01:00:00+00:00",
        finished_at="2026-12-10T02:00:00+00:00",
    )

    def event(event_id: int, data: EventData) -> RunEvent:
        return RunEvent(event_id, "a", "step_refused", data, "2026-12-10T01:30:00+00:00")

    first = event_to_dict(
        StepRefused("memory_write", StepRefusal("blocked_by_policy", ("memory",), "memory_edit"))
    )
    last = event_to_dict(
        StepRefused("desktop_act", StepRefusal("owner_control", ("desktop_control",)))
    )
    [item] = activity_items([run], [event(1, first), event(2, last)], {"a": "Do it"}, {}, {}, None)
    assert item.refusal is not None
    assert item.refusal.reason == "owner_control"
    # No new kind, icon or action values join the row.
    assert item.kind == "chat" and item.icon == "chat"
    [plain] = activity_items([run], [], {"a": "Do it"}, {}, {}, None)
    assert plain.refusal is None
