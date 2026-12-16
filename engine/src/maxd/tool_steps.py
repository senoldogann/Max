"""One persisted step per tool call: what Max did, never what it read (task 548).

A step is an account plus technical details. It names the closed ``kind``
of the call, the tool, a target only where an allowlisted extractor can
name one without carrying content (a site's host, an app's name, a file's
name), a closed outcome and reason, counts, and timing. Typed values,
queries and page text never enter a step: every extractor in
``tool_step_targets`` reads one named argument of one named tool and
drops everything else.

The kind set is closed and has no catch-all. ``TOOL_STEP_TOOLS`` classifies
every tool the engine registers (``web_search`` is Max's own tool since
task 351, recorded like any other), plus ``subagent``, the Claude CLI's
sub-agent start (task 547), which never reaches the MCP server, so its step
is built from the stream's tool call instead. A tool mapped to ``None`` is
part of the answer itself (cards, a question), the same reading
``activity/actions.py`` gives it, so it records no step; a tool missing from
the table is a bug the unit test fails on, so a new tool has to choose its
kind. Kinds no tool uses yet (``file_move``, ``command_run`` and the rest)
are the spec's closed set, named now so the apps can word them before the
tools land.
"""

from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from maxd.agent.tools.step_timing import StepTiming, timing_from_dict
from maxd.json_types import JsonObject, JsonValue

type ToolStepKind = Literal[
    "page_open",
    "page_read",
    "page_act",
    "page_search",
    "web_search",
    "web_fetch",
    "app_open",
    "app_read",
    "app_act",
    "calendar_read",
    "calendar_write",
    "reminder_write",
    "memory_search",
    "memory_write",
    "soul_write",
    "identity_write",
    "goal_read",
    "goal_write",
    "schedule_read",
    "schedule_write",
    "file_read",
    "file_write",
    "file_move",
    "file_trash",
    "command_run",
    "approval_ask",
    "subagent_start",
]

TOOL_STEP_KINDS: tuple[ToolStepKind, ...] = (
    "page_open",
    "page_read",
    "page_act",
    "page_search",
    "web_search",
    "web_fetch",
    "app_open",
    "app_read",
    "app_act",
    "calendar_read",
    "calendar_write",
    "reminder_write",
    "memory_search",
    "memory_write",
    "soul_write",
    "identity_write",
    "goal_read",
    "goal_write",
    "schedule_read",
    "schedule_write",
    "file_read",
    "file_write",
    "file_move",
    "file_trash",
    "command_run",
    "approval_ask",
    "subagent_start",
)

type ToolStepOutcome = Literal["ok", "failed", "denied", "timed_out", "stopped", "unknown"]

#: Why a step did not simply succeed, as closed codes. The gate names the
#: refusals it makes; anything else that ends in a tool error is
#: ``tool_error``, because the result text is the model's to read, not a
#: code to parse back.
type ToolStepReason = Literal[
    "owner_denied",
    "approval_expired",
    "already_asking",
    "policy_blocked",
    "policy_unreadable",
    "hard_denied",
    "unshowable",
    "owner_control",
    "run_ended",
    "cancelled",
    "tool_error",
]
#: A bounded cause for a failed tool call, when the tool can name one.
#: The result text stays the model's; this is only the account and diagnostics.
type ToolStepError = Literal[
    "bot_check",
    "http_error",
    "timeout",
    "target_closed",
    "not_found",
    "unreachable",
    "parse_error",
    "withheld",
    "invalid_query",
    "other",
]

TOOL_STEP_ERRORS: tuple[ToolStepError, ...] = (
    "bot_check",
    "http_error",
    "timeout",
    "target_closed",
    "not_found",
    "unreachable",
    "parse_error",
    "withheld",
    "invalid_query",
    "other",
)

TOOL_STEP_REASONS: tuple[ToolStepReason, ...] = (
    "owner_denied",
    "approval_expired",
    "already_asking",
    "policy_blocked",
    "policy_unreadable",
    "hard_denied",
    "unshowable",
    "owner_control",
    "run_ended",
    "cancelled",
    "tool_error",
)


@dataclass(frozen=True, slots=True)
class ToolStepCounts:
    """How much a step touched, where the call itself says so.

    Only counts the arguments carry are recorded (files given to a page,
    steps in a batch); a result's size is never parsed back out of its
    text, so ``results`` and ``tabs`` stay unset until a tool reports
    them as data.
    """

    results: int | None = None
    files: int | None = None
    tabs: int | None = None
    items: int | None = None

    def to_dict(self) -> JsonObject:
        counts: JsonObject = {}
        for name in ("results", "files", "tabs", "items"):
            value = getattr(self, name)
            if value is not None:
                counts[name] = value
        return counts


@dataclass(frozen=True, slots=True)
class ToolStepEvent:
    """One tool call, as a persisted ``tool_step`` run event.

    ``agent`` is 0 for the main agent and 1, 2, ... for the CLI's
    sub-agents in the order they started, and ``depth`` is its nesting
    (task 547). ``duration_ms`` is ``None`` only for the step built from
    the stream (a sub-agent start), whose timing the engine never sees.
    """

    call_id: str
    kind: ToolStepKind
    tool: str
    target: str | None
    outcome: ToolStepOutcome
    reason: ToolStepReason | None
    started_at: str
    duration_ms: int | None
    agent: int = 0
    depth: int = 0
    counts: ToolStepCounts = field(default_factory=ToolStepCounts)
    #: Per desktop step clocks (task 690); empty for every other step.
    timings: tuple[StepTiming, ...] = ()
    #: A bounded failure cause, when the tool gave one; never the query.
    error_code: ToolStepError | None = None


#: The gate's refusal for the call this task is running, if it made one.
#: The gate checks inside the tool handler, in the MCP call's own task,
#: so the call site reads the code back from here instead of parsing the
#: result text the model gets. Parallel calls run in separate tasks and
#: never see each other's note.
_REFUSAL: ContextVar[ToolStepReason | None] = ContextVar("max_tool_step_refusal", default=None)


def note_step_refusal(reason: ToolStepReason) -> None:
    """Record why the gate refused the call now running."""
    _REFUSAL.set(reason)


def clear_step_refusal() -> None:
    """Forget any refusal noted before this call started."""
    _REFUSAL.set(None)


def take_step_refusal() -> ToolStepReason | None:
    """The refusal noted for this call, clearing it for the next."""
    reason = _REFUSAL.get()
    _REFUSAL.set(None)
    return reason


def call_outcome(
    is_error: bool, refusal: ToolStepReason | None
) -> tuple[ToolStepOutcome, ToolStepReason | None]:
    """How a finished call reads: a gate refusal is a denial, not a failure."""
    if not is_error:
        return "ok", None
    if refusal is None:
        return "failed", "tool_error"
    if refusal == "approval_expired":
        return "timed_out", refusal
    if refusal in ("run_ended", "cancelled"):
        return "stopped", refusal
    return "denied", refusal


def utc_now_iso() -> str:
    """The step's start, in the store's ISO UTC form."""
    return datetime.now(UTC).isoformat()


def approval_step(
    tool: str,
    *,
    target: str | None,
    outcome: ToolStepOutcome,
    reason: ToolStepReason | None,
    started_at: str,
    duration_ms: int,
) -> ToolStepEvent:
    """The step for one approval wait, with the decision as its outcome."""
    return ToolStepEvent(
        call_id=uuid4().hex,
        kind="approval_ask",
        tool=tool,
        target=target,
        outcome=outcome,
        reason=reason,
        started_at=started_at,
        duration_ms=duration_ms,
    )


#: The provider's id for the tool call this task is running (task 547), when the
#: client sent one; the run's ledger maps it to the agent that made the call, so
#: every step the call records (its approval wait included) names that agent.
_CALL_ID: ContextVar[str | None] = ContextVar("max_tool_step_call_id", default=None)


def note_step_call(call_id: str | None) -> None:
    """Record the provider's id for the call now running, or that it has none."""
    _CALL_ID.set(call_id)


def step_call_id() -> str | None:
    """The provider's id for the call now running, when it sent one."""
    return _CALL_ID.get()


def stream_step(
    call_id: str, tool: str, started_at: str, *, agent: int = 0, depth: int = 0
) -> ToolStepEvent:
    """The step for a call the CLI runs itself, built from the stream's tool call.

    Only a sub-agent start (``tool`` is ``subagent``) is one: it never reaches
    the MCP server, so the outcome is ``unknown`` and the duration ``None``; the
    sub-agent's instructions never enter it. ``agent`` is the agent that
    started the sub-agent.
    """
    return ToolStepEvent(
        call_id=call_id,
        kind="subagent_start",
        tool=tool,
        target=None,
        outcome="unknown",
        reason=None,
        started_at=started_at,
        duration_ms=None,
        agent=agent,
        depth=depth,
    )


def tool_step_to_dict(event: ToolStepEvent) -> JsonObject:
    """Serialise one step to its persisted JSON object form."""
    data: JsonObject = {
        "type": "tool_step",
        "call_id": event.call_id,
        "agent": event.agent,
        "depth": event.depth,
        "kind": event.kind,
        "tool": event.tool,
        "target": event.target,
        "outcome": event.outcome,
        "reason": event.reason,
        "counts": event.counts.to_dict(),
        "started_at": event.started_at,
        "duration_ms": event.duration_ms,
    }
    if event.timings:
        data["timings"] = [timing.to_dict() for timing in event.timings]
    if event.error_code is not None:
        data["error_code"] = event.error_code
    return data


def _require_string(data: JsonObject, key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"tool step field {key!r} must be a non-empty string")
    return value


def _optional_string(data: JsonObject, key: str) -> str | None:
    value = data.get(key)
    if value is None or isinstance(value, str):
        return value
    raise ValueError(f"tool step field {key!r} must be a string or null")


def _require_int(data: JsonObject, key: str) -> int:
    value = data.get(key)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise ValueError(f"tool step field {key!r} must be a non-negative integer")


def _counts_from_dict(raw: JsonValue) -> ToolStepCounts:
    if raw is None:
        return ToolStepCounts()
    if not isinstance(raw, dict):
        raise ValueError("tool step field 'counts' must be an object")
    values: dict[str, int | None] = {}
    for name in ("results", "files", "tabs", "items"):
        value = raw.get(name)
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool) or value < 0
        ):
            raise ValueError(f"tool step count {name!r} must be a non-negative integer")
        values[name] = value
    return ToolStepCounts(**values)


def tool_step_from_dict(data: JsonObject) -> ToolStepEvent:
    """Parse a persisted step; an unknown kind, outcome or reason fails.

    The store only ever holds steps this engine wrote, so a value
    outside the closed sets is corruption, not a newer engine: the
    open reading for future values is the apps' side of the wire.
    """
    kind = data.get("kind")
    if kind not in TOOL_STEP_KINDS:
        raise ValueError(f"unknown tool step kind {kind!r}")
    outcome = data.get("outcome")
    if outcome not in ("ok", "failed", "denied", "timed_out", "stopped", "unknown"):
        raise ValueError(f"unknown tool step outcome {outcome!r}")
    reason = data.get("reason")
    if reason is not None and reason not in TOOL_STEP_REASONS:
        raise ValueError(f"unknown tool step reason {reason!r}")
    duration = data.get("duration_ms")
    if duration is not None and (
        not isinstance(duration, int) or isinstance(duration, bool) or duration < 0
    ):
        raise ValueError("tool step field 'duration_ms' must be a non-negative integer or null")
    raw_timings = data.get("timings")
    timings: tuple[StepTiming, ...] = ()
    if raw_timings is not None:
        if not isinstance(raw_timings, list):
            raise ValueError("tool step field 'timings' must be a list")
        timings = tuple(timing_from_dict(item) for item in raw_timings)
    error_code = data.get("error_code")
    if error_code is not None and error_code not in TOOL_STEP_ERRORS:
        raise ValueError(f"unknown tool step error_code {error_code!r}")
    return ToolStepEvent(
        call_id=_require_string(data, "call_id"),
        kind=kind,
        tool=_require_string(data, "tool"),
        target=_optional_string(data, "target"),
        outcome=outcome,
        reason=reason,
        started_at=_require_string(data, "started_at"),
        duration_ms=duration,
        agent=_require_int(data, "agent"),
        depth=_require_int(data, "depth"),
        counts=_counts_from_dict(data.get("counts")),
        timings=timings,
        error_code=error_code,
    )


def group_steps(steps: list[ToolStepEvent]) -> list[tuple[int, list[ToolStepEvent]]]:
    """Steps grouped by agent: main (0) first, then sub-agents in
    start order, each group in recorded order (task 539)."""
    groups: dict[int, list[ToolStepEvent]] = {}
    for step in steps:
        groups.setdefault(step.agent, []).append(step)
    return [(agent, groups[agent]) for agent in sorted(groups)]
