"""The shared tool-call lifecycle after run authorization.

Both tool routes run through here: the MCP server's calls and the Go
run's in-process ``web_fetch``. Counting the call, the diagnostics
line and the persisted ``tool_step`` event (task 548) therefore live
in one place, so a Go call records its step exactly like an MCP one.

The owner-control wait also lives here, as one outer loop (task 597):
while the owner holds a run, every tool call of that run blocks here
until the hand-back, in one slice under the CLI's tool timeout, so the
model cannot act on the page, ask the owner or end the run meanwhile.
The inner guards stay instant refusals; a refusal that lands during a
call (a take-over mid-dispatch, after an approval, or at the
``fill_secret`` check) comes back here and waits instead of reaching
the model. After the hand-back a page-changing call does not run: it
returns look-first. Reads and non-page calls that waited just run.
"""

import asyncio
import logging
from dataclasses import replace
from functools import partial
from time import perf_counter

from maxd.agent.prompt_claude import SUB_AGENT_TYPE
from maxd.agent.run_context import RunContext
from maxd.agent.tools import refusal_recording
from maxd.agent.tools.owner_control import (
    CROSS_RUN_TOOLS,
    ENDED_REFUSAL,
    INPUT_TOOLS,
    PAGE_CHANGING_TOOLS,
    look_first_refusal,
    owner_step_refusal,
)
from maxd.agent.tools.progress_watch import observed_result, stop_refusal
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.agent.tools.step_timing import reset_call_timings, take_call_timings
from maxd.diagnostics.current import write_line
from maxd.diagnostics.lines import ToolStep
from maxd.live.handoff import (
    CROSS_OWNER_REFUSAL,
    OWNER_HAS_CONTROL,
    OWNER_REFUSAL,
    OwnerControl,
)
from maxd.providers.claude_cli.names import MCP_WAIT_MS
from maxd.step_refused import StepRefusal, StepRefused
from maxd.tool_step_targets import TOOL_STEP_TOOLS, call_step
from maxd.tool_steps import (
    call_outcome,
    clear_step_refusal,
    note_step_call,
    note_step_refusal,
    step_call_id,
    take_step_refusal,
    utc_now_iso,
)

logger = logging.getLogger(__name__)

#: Tools that draw something for the owner. They must run alone in a model
#: step, so a card never shows results another running tool has not returned.
ITEM_TOOLS = frozenset(
    {"present_items", "present_page", "ask_owner", "request_secret", "request_owner_help"}
)
#: Tools that add generated images directly to the owner's reply (task 638).
IMAGE_TOOLS = frozenset({"generate_image"})
#: The memory writers a sub-agent may not use (task 547, review 529 r2): only Max
#: saves memory, after the main agent's review of the worker's report.
MEMORY_TOOLS = frozenset({"memory_edit", "memory_append", "memory_write"})
#: The tools that leave an instruction for later runs, which a sub-agent may not use
#: (task 547, review 529 r3): a schedule's prompt runs later as the main agent, so a
#: worker creating one would raise its own power.
#: A goal's progress note and a saved browser action are kept for later runs too
#: (review 529 r4, L1).
PERSIST_TOOLS = frozenset(
    {"schedule_create", "goal_create", "goal_update_progress", "browser_action_save"}
)
#: The most a call waits for the stream to name the agent that made it (task 547).
#: The CLI writes the call's line before calling, so a named call never waits, and
#: an unnamed one only means the reader is behind: it commits every earlier event
#: first, each through SQLite's 5 s busy timeout. The wait ends the moment the call
#: is named or the stream ends; this cap only bounds a stream that does neither,
#: and is long so a busy database never refuses the main agent (review 529 r3).
_AGENT_WAIT_SECONDS = 30.0
#: A sub-agent's card, question or secret request: only the main agent talks to the owner.
SUB_AGENT_ITEM_REFUSAL = (
    "Only Max shows cards, asks the owner, requests a secret or asks for the owner's "
    "hands; put it in your report instead."
)
#: Only the main agent chooses which images to attach to the reply.
SUB_AGENT_IMAGE_REFUSAL = (
    "Only Max generates images for the reply; describe the image in your report instead."
)
#: A sub-agent's memory write: its report is the only way its finding reaches Max.
SUB_AGENT_MEMORY_REFUSAL = "Only Max saves memory; put it in your report instead."
#: A sub-agent's schedule or goal: only Max sets work for later runs.
SUB_AGENT_PERSIST_REFUSAL = (
    "Only Max saves schedules, goals and browser actions; put it in your report instead."
)
#: How dispatch's refusals record (task 387): the engine refuses the step outright.
_DISPATCH_STEP_REFUSAL = StepRefusal("hard_denied")
#: The CLI sent a call id and the stream still never named it, so Max cannot tell
#: which agent made the call: it runs nothing it cannot trace (review 529 r2).
UNTRACED_AGENT_REFUSAL = "Max could not tell which agent made this call, so it did not run."
#: An agent type Max did not define: a future or renamed CLI type would otherwise
#: run on its own prompt with Max's tools (review 529 r2).
FOREIGN_AGENT_REFUSAL = "Only the max-worker sub-agent may use Max's tools."

#: How long one call may wait out a hold, counted from the call's start:
#: the CLI's per-call timeout (``MCP_WAIT_MS``) less a margin for the
#: call to return and the model to repeat it. An approval inside the
#: call may already have taken most of the timeout, so the slice is a
#: deadline from the start, never a fresh wait per refusal (task 597).
WAIT_SLICE_SECONDS = MCP_WAIT_MS / 1000 - 120


def _sink_step(
    run_id: str,
    registry: ToolRegistry,
    name: str,
    result: ToolResult,
    started: float,
    model_gap_ms: int | None = None,
    ttft_ms: int | None = None,
) -> None:
    """One ``tool_step`` line per call; a name the registry does not know is ``external``."""
    tool = name if name in {spec.name for spec in registry.specs} else "external"
    write_line(
        ToolStep(
            run_id,
            tool,
            "error" if result.is_error else "ok",
            round((perf_counter() - started) * 1000, 3),
            result.error_code if result.is_error else None,
            model_gap_ms=model_gap_ms,
            ttft_ms=ttft_ms,
        )
    )


async def _record_step(
    run: RunContext,
    registry: ToolRegistry,
    name: str,
    arguments: JsonObject,
    result: ToolResult,
    started_at: str,
    started: float,
    cancelled: bool,
    refusals: refusal_recording.RefusalWrites,
) -> None:
    """Persist this call's ``tool_step`` run event (task 548).

    A name the registry does not know records nothing: it is the model's
    word, not a tool, and the closed kind table has no kind for it. The
    diagnostics line above still counts it as ``external``.
    """
    refusal = take_step_refusal()
    if name not in TOOL_STEP_TOOLS or run.activity.step_sink is None:
        if refusals:
            await run.activity.step_writes.submit(refusal_recording.write_refusals, refusals)
        return
    if name not in {spec.name for spec in registry.specs}:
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
        error_code=result.error_code if outcome == "failed" else None,
    )
    timings = take_call_timings()
    if step is not None and timings:
        gap, ttft = run.activity.call_timing(step_call_id())
        step = replace(
            step,
            timings=tuple(replace(timing, model_gap_ms=gap, ttft_ms=ttft) for timing in timings),
        )
    if step is None and not refusals:
        return

    def persist() -> None:
        # A refusal and its finished step register before either write.
        refusal_recording.write_refusals(refusals)
        if step is not None:
            run.activity.record_step(step)

    try:
        await run.activity.step_writes.submit(persist)
    except Exception as error:
        # The step is an account of the call, never a reason to fail it.
        logger.warning(
            "tool_step_record_failed",
            extra={"run_id": run.run_id, "error": type(error).__name__},
        )


async def _call_agent(run: RunContext, call_id: str | None) -> tuple[int, int, str | None] | None:
    """The agent the stream named for ``call_id``, or ``None`` when it named none.

    A call with no provider id names no agent: the caller lets it run as the main
    agent's only in a run that starts no sub-agents (review 529 r4, M1). A call with
    an id waits for the stream to name it; a stream that ended, or passed the cap,
    without naming it leaves ``None``, and the caller refuses the call (review 529 r2).
    """
    if call_id is None:
        return None
    await run.activity.wait_for_call(call_id, _AGENT_WAIT_SECONDS)
    return run.activity.agent_record(call_id)


def _agent_refusal(record: tuple[int, int, str | None], name: str) -> ToolResult | None:
    """Max's refusal for a sub-agent's call, or ``None`` when the call may run."""
    _, _, kind = record
    if name in ITEM_TOOLS:
        return ToolResult(SUB_AGENT_ITEM_REFUSAL, True)
    if name in IMAGE_TOOLS:
        return ToolResult(SUB_AGENT_IMAGE_REFUSAL, True)
    if name in MEMORY_TOOLS:
        return ToolResult(SUB_AGENT_MEMORY_REFUSAL, True)
    if name in PERSIST_TOOLS:
        return ToolResult(SUB_AGENT_PERSIST_REFUSAL, True)
    if kind != SUB_AGENT_TYPE:
        return ToolResult(FOREIGN_AGENT_REFUSAL, True)
    return None


def _owner_refused(result: ToolResult) -> bool:
    """Whether ``result`` is an inner owner-control refusal landed during the call.

    The typed refusal covers the guards and the gate (before the card,
    after an approval, mid-dispatch through ``live``); the text prefix
    covers the ``fill_secret`` check, whose refusal carries no typed
    refusal when the owner check fires before the gate's ``live``.
    """
    if not result.is_error:
        # A success carrying a refusal (an extension loaded for this run
        # only, its persistence refused) is a result, not a refusal.
        return False
    if result.refusal is not None and result.refusal.reason == "owner_control":
        return True
    return result.text.startswith(f"error [{OWNER_HAS_CONTROL}]")


def _refusal_for(name: str) -> StepRefusal:
    """The typed refusal a waited call records, by tool where one is named."""
    if name in INPUT_TOOLS:
        return owner_step_refusal(name)
    return StepRefusal("owner_control")


async def _call_waiting_out_a_hold(
    run: RunContext,
    registry: ToolRegistry,
    name: str,
    arguments: JsonObject,
    control: OwnerControl,
    alongside: bool,
    call_id: str | None,
) -> ToolResult:
    """Run one call, waiting out an owner hold before and during it.

    The loop re-reads the board after every wake, so a take-back-take
    race and two connections holding at once resolve on the state, not
    on the wake. ``ended`` is checked first: a stopped run's call never
    runs, however the wait ended.

    A call already in flight when the owner takes over does not return
    to the model while held either (review 597): its result is held
    here until the hand-back, so the model cannot answer, ask or finish
    meanwhile. A page-changing call that failed under the hold then
    returns look-first instead of its error; a call that succeeded, and
    every non-page call, returns its own result after the hand-back.
    """
    deadline = control.now() + WAIT_SLICE_SECONDS
    waited_own = False
    pending: ToolResult | None = None
    while True:
        generation = control.generation
        state = control.get(run.run_id)
        if state.ended or control.closed:
            note_step_refusal("run_ended")
            return ToolResult(ENDED_REFUSAL, True)
        own_held = bool(state.owners)
        # An extension load or remove acts on the shared profile, so it
        # also waits while the owner holds another run (task 597).
        cross_held = name in CROSS_RUN_TOOLS and control.any_held()
        if own_held or cross_held:
            waited_own = waited_own or own_held
            if control.now() >= deadline:
                # The slice is spent and the owner still holds the run:
                # the model repeats the call, which waits a fresh slice.
                note_step_refusal("owner_control")
                return ToolResult(OWNER_REFUSAL, True, refusal=_refusal_for(name))
            # Keep refusals from a call parked behind the owner's hands
            # visible even if the request never reaches a final result.
            if writes := refusal_recording.take_refusals():
                await run.activity.step_writes.submit(refusal_recording.write_refusals, writes)
            await control.wait_change(generation, deadline, run.run_id)
            continue
        if pending is not None:
            if waited_own and name in PAGE_CHANGING_TOOLS and pending.is_error:
                note_step_refusal("owner_control")
                return ToolResult(look_first_refusal(), True, refusal=_refusal_for(name))
            return pending
        if waited_own and name in PAGE_CHANGING_TOOLS:
            # The hand-back came while this call waited: the page is as
            # the owner left it, so it does not run on a stale view.
            note_step_refusal("owner_control")
            return ToolResult(look_first_refusal(), True, refusal=_refusal_for(name))
        # The inner call keeps main's sub-agent guards (task 547): a
        # card beside a running tool, an untraced call and a sub-agent's
        # card, memory write or schedule are refused inside the wait, so
        # the refusal is held like any other result while the owner holds.
        result = await _call(run, registry, name, arguments, call_id, alongside)
        # Hold the result while the owner holds the run, and treat an
        # inner owner-control refusal the same: the loop above waits,
        # then decides look-first or the result itself. A refusal with
        # the hand-back already done still looks first, because the
        # call failed under the hold.
        if control.get(run.run_id).owners or (
            _owner_refused(result)
            and name in PAGE_CHANGING_TOOLS
            and not result.text.startswith(CROSS_OWNER_REFUSAL)
        ):
            waited_own = True
        pending = result


def visible_tool_metadata(run: RunContext, name: str) -> bool:
    """A listed tool is visible to help only when the caller can reach dispatch."""
    call_id = step_call_id()
    if run.activity.made_by_main_agent(call_id):
        return True
    record = run.activity.agent_record(call_id) if call_id is not None else None
    return record is not None and record[0] > 0 and _agent_refusal(record, name) is None


def _record_dispatch_refusal(run: RunContext, name: str) -> None:
    try:
        run.activity.record_refusal(StepRefused(name, _DISPATCH_STEP_REFUSAL))
    except Exception as error:
        # The event is an account of the refusal, never a reason to change it.
        logger.error(
            "step_refused_write_failed",
            extra={"run_id": run.run_id, "reason": "hard_denied", "error": str(error)},
        )


def _refused(run: RunContext, registry: ToolRegistry, name: str, result: ToolResult) -> ToolResult:
    note_step_refusal("hard_denied")
    if run.activity.refusal_sink is not None and name in {spec.name for spec in registry.specs}:
        refusal_recording.stage_refusal(run, partial(_record_dispatch_refusal, run, name))
    return result


async def _call(
    run: RunContext,
    registry: ToolRegistry,
    name: str,
    arguments: JsonObject,
    call_id: str | None,
    alongside: bool,
) -> ToolResult:
    """The call itself, after the refusals that keep its effects with the main agent.

    A card drawn beside a running tool is refused (task 547), a call the CLI sent an id
    for but the stream never named is refused (review 529 r2), and a sub-agent's call is
    refused where only Max may act: a card, question or secret request (review 529 r1),
    a generated image (task 638), a memory write, or any tool when its type is not
    ``max-worker`` (review 529 r2), or
    a new schedule or goal (review 529 r3), or a goal's progress note or a saved browser
    action (review 529 r4). A call without an id in a run that may start sub-agents is
    refused too (review 529 r4). Each of those records as a refused step.
    """
    # First, so the call's step names its agent whatever refuses it (review 529 r3).
    record = await _call_agent(run, call_id)
    if name in ITEM_TOOLS and alongside:
        return ToolResult("draw it from the results", True)
    # An id-less call in a run with sub-agents cannot be traced either (review 529 r4, M1).
    if record is None and (call_id is not None or run.activity.sub_agents):
        return _refused(run, registry, name, ToolResult(UNTRACED_AGENT_REFUSAL, True))
    if record is not None and record[0] > 0:
        refusal = _agent_refusal(record, name)
        if refusal is not None:
            return _refused(run, registry, name, refusal)
    return await registry.call(run, name, arguments)


async def dispatch_tool(
    run: RunContext,
    registry: ToolRegistry,
    name: str,
    arguments: JsonObject,
    control: OwnerControl,
    call_id: str | None = None,
) -> ToolResult:
    """Run one call, waiting out an owner hold on ``control`` (task 597).

    ``call_id`` is the provider's id for the call, when the client sent
    one, so its steps name the agent (main or sub-agent) that made it
    (task 547). ``control`` is the live-view board the MCP route shares
    with the tool guards: it is read when the result is judged, so a
    surface call made while the owner holds control is parked (task 381)."""
    started = perf_counter()
    started_at = utc_now_iso()
    clear_step_refusal()
    reset_call_timings()
    note_step_call(call_id)
    model_gap_ms, ttft_ms = run.activity.call_timing(step_call_id())
    # A run the progress watchdog stopped runs no more tools; the
    # refusal repeats the reason until the stream ends the run.
    refusal = stop_refusal(run)
    if refusal is not None:
        _sink_step(
            run.run_id,
            registry,
            name,
            refusal,
            started,
            model_gap_ms=model_gap_ms,
            ttft_ms=ttft_ms,
        )
        await _record_step(run, registry, name, arguments, refusal, started_at, started, False, ())
        return refusal
    # Count this call so an item tool can tell whether another tool is
    # still running in the same model step (the drawn-too-early rule).
    alongside = run.activity.begin()
    result = ToolResult("", True)
    cancelled = False
    batch = refusal_recording.begin_refusals(run)
    try:
        result = await _call_waiting_out_a_hold(
            run, registry, name, arguments, control, alongside, call_id
        )
    except asyncio.CancelledError:
        cancelled = True
        raise
    finally:
        refusals = refusal_recording.end_refusals(batch)
        run.activity.end()
        _sink_step(
            run.run_id,
            registry,
            name,
            result,
            started,
            model_gap_ms=model_gap_ms,
            ttft_ms=ttft_ms,
        )
        # The agent wait came before the call, so the step names its agent here; a
        # stop during that wait still records the step (found in review 529 r1).
        await _record_step(
            run, registry, name, arguments, result, started_at, started, cancelled, refusals
        )
    # An owner hold is a wait, not a loop: a call refused because the owner holds
    # the run, or because it ended, never counts toward a repeat or a failure
    # streak, however often the model retries it.
    if _owner_refused(result) or result.text == ENDED_REFUSAL:
        return result
    owner_holds = bool(control.get(run.run_id).owners)
    return observed_result(run, name, arguments, result, owner_holds)
