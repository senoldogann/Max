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
#: A sub-agent's card, question or secret request: only the main agent talks to the owner.
SUB_AGENT_ITEM_REFUSAL = (
    "Only Max shows cards, asks the owner or requests a secret; put it in your report instead."
)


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


async def _from_sub_agent(run: RunContext, call_id: str | None) -> bool:
    """Whether the stream names a sub-agent as the maker of ``call_id``.

    A call with no provider id, or one the stream has not named within the wait, is the
    main agent's: the CLI writes a call's line before it calls, so the wait is a guard.
    """
    if call_id is None:
        return False
    if run.activity.agent_of(call_id) is None:
        await run.activity.wait_for_call(call_id, _AGENT_WAIT_SECONDS)
    agent = run.activity.agent_of(call_id)
    return agent is not None and agent[0] > 0


async def _call(
    run: RunContext,
    registry: ToolRegistry,
    name: str,
    arguments: JsonObject,
    call_id: str | None,
    alongside: bool,
) -> ToolResult:
    """The call itself, after the item tools' two refusals: a card drawn beside a running
    tool, and a card, question or secret request from a sub-agent, whose words would
    reach the owner without passing Max's review (found in review 529 r1)."""
    if name in ITEM_TOOLS:
        if alongside:
            return ToolResult("draw it from the results", True)
        if await _from_sub_agent(run, call_id):
            return ToolResult(SUB_AGENT_ITEM_REFUSAL, True)
    return await registry.call(run, name, arguments)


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
        result = await _call(run, registry, name, arguments, call_id, alongside)
        return result
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        run.activity.end()
        _sink_step(run.run_id, registry, name, result, started)
        try:
            if call_id is not None and not cancelled and run.activity.agent_of(call_id) is None:
                await run.activity.wait_for_call(call_id, _AGENT_WAIT_SECONDS)
        finally:
            # A stop during that wait must not drop the step of a call that already
            # ran (found in review 529 r1): the step is recorded, then the stop goes on.
            _record_step(run, registry, name, arguments, result, started_at, started, cancelled)
