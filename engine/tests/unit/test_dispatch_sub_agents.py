"""Unit tests: what the shared dispatch does with a sub-agent's call (task 547).

A sub-agent's call is told from the main agent's by the provider's call id the run's
stream named (``RunActivity.note_call_agent``).
"""

import asyncio
from contextlib import suppress

import pytest

from maxd.agent.run_context import ConversationTaint, RunActivity, RunContext
from maxd.agent.tools import dispatch
from maxd.agent.tools.dispatch import (
    FOREIGN_AGENT_REFUSAL,
    SUB_AGENT_ITEM_REFUSAL,
    SUB_AGENT_MEMORY_REFUSAL,
    UNTRACED_AGENT_REFUSAL,
    dispatch_tool,
)
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.diagnostics.lines import DiagnosticsLine, ToolStep
from maxd.live.handoff import OwnerControl
from maxd.tool_steps import ToolStepEvent
from support.waits import HANG_GUARD_SECONDS


def _run(steps: list[ToolStepEvent]) -> RunContext:
    return RunContext(
        "run-1",
        "ask_risky",
        None,
        "chat-1",
        ConversationTaint(False),
        RunActivity(step_sink=steps.append),
    )


def _registry(name: str, called: list[str]) -> ToolRegistry:
    async def handler(run: RunContext, arguments: JsonObject) -> ToolResult:
        del run, arguments
        called.append(name)
        return ToolResult("ok", False)

    return ToolRegistry([(ToolSpec(name, "", {"type": "object"}), handler)])


def test_a_sub_agent_cannot_draw_a_card_ask_or_request_a_secret() -> None:
    """Found in review 529 r1: a sub-agent reading a hostile page could call an item tool
    itself, and its words reached the owner without passing Max's review."""
    tools = ("present_items", "present_page", "ask_owner", "request_secret", "request_owner_help")
    for tool in tools:
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("sub-call", 1, 1, "max-worker")
        result = asyncio.run(
            dispatch_tool(run, _registry(tool, called), tool, {}, OwnerControl(), "sub-call")
        )
        assert result == ToolResult(SUB_AGENT_ITEM_REFUSAL, True)
        assert called == []


def test_a_call_the_stream_never_names_is_refused() -> None:
    """Found in review 529 r2: a nested max-worker's stream lines never arrive, so its
    calls looked like the main agent's after the 250 ms wait and drew cards through
    Max; every call with a provider id the stream never names is now refused, once the
    stream has ended (review 529 r3)."""
    for tool in ("present_items", "browser_navigate", "memory_edit"):
        called: list[str] = []
        run = _run([])
        run.activity.close_stream()
        result = asyncio.run(
            dispatch_tool(run, _registry(tool, called), tool, {}, OwnerControl(), "never-named")
        )
        assert result == ToolResult(UNTRACED_AGENT_REFUSAL, True)
        assert called == []


def test_a_call_still_unnamed_at_the_cap_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 529 r3 (N1) waits for a lagged reader, but a stream that stays open and
    never names the call still ends in a refusal, never in the main agent's name."""
    monkeypatch.setattr(dispatch, "_AGENT_WAIT_SECONDS", 0.01)
    called: list[str] = []
    registry = _registry("present_items", called)
    result = asyncio.run(
        dispatch_tool(_run([]), registry, "present_items", {}, OwnerControl(), "never-named")
    )
    assert result == ToolResult(UNTRACED_AGENT_REFUSAL, True)
    assert called == []


def test_the_stream_ending_refuses_a_waiting_unnamed_call() -> None:
    """Review 529 r3 (N1): the long wait for a lagged reader ends as soon as the run's
    stream ends, so an id it never named is refused then, not after the cap."""
    called: list[str] = []
    assert asyncio.run(_closed_while_waiting(_run([]), called)) == ToolResult(
        UNTRACED_AGENT_REFUSAL, True
    )
    assert called == []


async def _closed_while_waiting(run: RunContext, called: list[str]) -> ToolResult:
    registry = _registry("present_items", called)
    task = asyncio.create_task(
        dispatch_tool(run, registry, "present_items", {}, OwnerControl(), "unnamed")
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    run.activity.close_stream()
    # Woken by the close, not the 30 s cap: a few loop turns are enough.
    for _ in range(5):
        await asyncio.sleep(0)
    assert task.done()
    return task.result()


def test_a_foreign_sub_agent_type_cannot_use_any_max_tool() -> None:
    """Found in review 529 r2: a future or renamed CLI agent type would otherwise run on
    its own prompt with Max's tools; the stream's type is checked at Max's layer, so the
    CLI's deny-list is no longer the only guard."""
    for tool in ("browser_navigate", "goal_list", "present_items", "memory_write"):
        called: list[str] = []
        run = _run([])
        run.activity.note_call_agent("foreign-call", 1, 1, "researcher")
        result = asyncio.run(
            dispatch_tool(run, _registry(tool, called), tool, {}, OwnerControl(), "foreign-call")
        )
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
        result = asyncio.run(
            dispatch_tool(run, _registry(tool, called), tool, {}, OwnerControl(), "memory-call")
        )
        assert result == ToolResult(SUB_AGENT_MEMORY_REFUSAL, True)
        assert called == []


def test_a_max_worker_still_uses_the_other_tools() -> None:
    """Review 529 r2 refuses only what a worker must not do: its other Max tools still run."""
    called: list[str] = []
    run = _run([])
    run.activity.note_call_agent("worker-call", 1, 1, "max-worker")
    result = asyncio.run(
        dispatch_tool(
            run,
            _registry("browser_navigate", called),
            "browser_navigate",
            {},
            OwnerControl(),
            "worker-call",
        )
    )
    assert result == ToolResult("ok", False)
    assert called == ["browser_navigate"]


def test_the_main_agent_still_draws_its_cards() -> None:
    called: list[str] = []
    run = _run([])
    run.activity.note_call_agent("main-call", 0, 0)
    registry = _registry("present_items", called)
    result = asyncio.run(
        dispatch_tool(run, registry, "present_items", {}, OwnerControl(), "main-call")
    )
    assert result == ToolResult("ok", False)
    # A client that sends no call id is the main agent too.
    unnamed = asyncio.run(dispatch_tool(run, registry, "present_items", {}, OwnerControl()))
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
        dispatch_tool(run, registry, "browser_navigate", arguments, OwnerControl(), "unnamed")
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert not task.done()
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def test_a_main_agent_call_the_reader_names_late_still_runs() -> None:
    """Found in review 529 r3 (N1): the stream reader persists every earlier event
    serially, so a contended database put it more than 250 ms behind, and the main
    agent's own ``present_items`` was refused as untraced; the call now waits for the
    reader instead of refusing on a short timer."""
    called: list[str] = []
    result = asyncio.run(_named_late(_run([]), called))
    assert result == ToolResult("ok", False)
    assert called == ["present_items"]


async def _named_late(run: RunContext, called: list[str]) -> ToolResult:
    """Dispatch a call, and name it as the main agent's only after the reader lagged."""
    registry = _registry("present_items", called)
    task = asyncio.create_task(
        dispatch_tool(run, registry, "present_items", {}, OwnerControl(), "lagged")
    )
    # Longer than the old 250 ms wait: a reader stuck behind a busy database.
    await asyncio.sleep(0.5)
    run.activity.note_call_agent("lagged", 0, 0)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        return await task


@pytest.mark.parametrize("held", [False, True])
def test_tool_diagnostics_uses_late_timing(monkeypatch: pytest.MonkeyPatch, held: bool) -> None:
    """#1115 captured timing before the existing recognition wait could supply it."""
    records: list[DiagnosticsLine] = []
    monkeypatch.setattr(dispatch, "write_line", records.append)
    asyncio.run(_tool_clocks_after_recognition(monkeypatch, held))
    [step] = records
    assert isinstance(step, ToolStep)
    assert (step.outcome, step.model_gap_ms, step.ttft_ms) == ("ok", 1250, 700)


async def _tool_clocks_after_recognition(monkeypatch: pytest.MonkeyPatch, held: bool) -> None:
    waiting, parked = asyncio.Event(), asyncio.Event()
    original = RunActivity.wait_for_call

    async def mark(activity: RunActivity, call_id: str, timeout: float) -> None:
        waiting.set()
        await original(activity, call_id, timeout)

    monkeypatch.setattr(RunActivity, "wait_for_call", mark)
    control, run = OwnerControl(), _run([])
    original_hold = OwnerControl.wait_change

    async def mark_hold(
        board: OwnerControl, generation: int, deadline: float, run_id: str | None = None
    ) -> None:
        parked.set()
        await original_hold(board, generation, deadline, run_id)

    if held:
        monkeypatch.setattr(OwnerControl, "wait_change", mark_hold)
        control.take_over(run.run_id, "fixture")
    called: list[str] = []
    task = asyncio.create_task(
        dispatch_tool(run, _registry("goal_list", called), "goal_list", {}, control, "late")
    )
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await (parked if held else waiting).wait()
        assert not called
        run.activity.note_call_timing("late", 1250, 700)
        run.activity.note_call_agent("late", 0, 0)
        if held:
            control.hand_back(run.run_id, "fixture")
        assert await task == ToolResult("ok", False)
    assert called == ["goal_list"]
