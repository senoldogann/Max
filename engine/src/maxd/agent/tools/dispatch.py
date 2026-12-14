"""The shared tool-call lifecycle after run authorization.

Both tool routes run through here: the MCP server's calls and the Go
run's in-process ``web_fetch``. Counting the call, the diagnostics
line and the persisted ``tool_step`` event (task 548) therefore live
in one place, so a Go call records its step exactly like an MCP one.
"""

import asyncio
import logging
from time import perf_counter

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.diagnostics.current import write_line
from maxd.diagnostics.lines import ToolStep
from maxd.tool_step_targets import TOOL_STEP_TOOLS, call_step
from maxd.tool_steps import (
    call_outcome,
    clear_step_refusal,
    note_step_call,
    take_step_refusal,
    utc_now_iso,
)

logger = logging.getLogger(__name__)

#: Tools that draw something for the owner. They must run alone in a model
#: step, so a card never shows results another running tool has not returned.
ITEM_TOOLS = frozenset({"present_items", "present_page", "ask_owner", "request_secret"})
#: How long a finished call waits for the stream to name the agent that made
#: it (task 547). The CLI writes the call's line before calling, so this is
#: normally zero; it only covers a stream reader that is a line behind.
_AGENT_WAIT_SECONDS = 0.25


def _sink_step(
    run_id: str, registry: ToolRegistry, name: str, result: ToolResult, started: float
) -> None:
    """One ``tool_step`` line per call; a name the registry does not know is ``external``."""
    tool = name if name in {spec.name for spec in registry.specs} else "external"
    write_line(
        ToolStep(
            run_id,
            tool,
            "error" if result.is_error else "ok",
            round((perf_counter() - started) * 1000, 3),
            None,
        )
    )


def _record_step(
    run: RunContext,
    registry: ToolRegistry,
    name: str,
    arguments: JsonObject,
    result: ToolResult,
    started_at: str,
    started: float,
    cancelled: bool,
) -> None:
    """Persist this call's ``tool_step`` run event (task 548).

    A name the registry does not know records nothing: it is the model's
    word, not a tool, and the closed kind table has no kind for it. The
    diagnostics line above still counts it as ``external``.
    """
    refusal = take_step_refusal()
    if name not in TOOL_STEP_TOOLS or name not in {spec.name for spec in registry.specs}:
        return
    outcome, reason = (
        ("stopped", "cancelled") if cancelled else call_outcome(result.is_error, refusal)
    )
    step = call_step(
        name,
        arguments,
        outcome=outcome,
        reason=reason,
        started_at=started_at,
        duration_ms=round((perf_counter() - started) * 1000),
    )
    if step is None:
        return
    try:
        run.activity.record_step(step)
    except Exception as error:
        # The step is an account of the call, never a reason to fail it.
        logger.warning(
            "tool_step_record_failed",
            extra={"run_id": run.run_id, "error": type(error).__name__},
        )


async def dispatch_tool(
    run: RunContext,
    registry: ToolRegistry,
    name: str,
    arguments: JsonObject,
    call_id: str | None = None,
) -> ToolResult:
    """Run one call; ``call_id`` is the provider's id for it, when the client sent one,
    so its steps name the agent (main or sub-agent) that made it (task 547)."""
    # Count this call so an item tool can tell whether another tool is
    # still running in the same model step (the drawn-too-early rule).
    alongside = run.activity.begin()
    started = perf_counter()
    started_at = utc_now_iso()
    clear_step_refusal()
    note_step_call(call_id)
    result = ToolResult("", True)
    cancelled = False
    try:
        result = (
            ToolResult("draw it from the results", True)
            if name in ITEM_TOOLS and alongside
            else await registry.call(run, name, arguments)
        )
        return result
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        run.activity.end()
        _sink_step(run.run_id, registry, name, result, started)
        if call_id is not None and not cancelled and run.activity.agent_of(call_id) is None:
            await run.activity.wait_for_call(call_id, _AGENT_WAIT_SECONDS)
        _record_step(run, registry, name, arguments, result, started_at, started, cancelled)
