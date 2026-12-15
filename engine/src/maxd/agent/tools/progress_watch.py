"""Wire the progress watchdog into the shared tool dispatch (task 339).

Every result a handler returns is judged by ``observe`` against the run's
history. A nudge or an ask is appended to that result, so the next thing
the model reads carries it. A stop marks the run: the result becomes an
error carrying the reason, later tool calls are refused without running,
and the run's stream ends with the reason as its terminal error (see
``run_stream``). The apps show their own ``no_progress`` line in its place.

The judging moment and whether the owner holds the run's live view are
stamped here (task 381): the watchdog itself stays pure, and a surface
call judged while the owner holds is parked rather than counted.
"""

import time
from dataclasses import replace
from typing import cast

from maxd.agent.progress import ObservedCall, ObservedResult
from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.json_types import JsonObject as WatchdogArguments


def stop_refusal(run: RunContext) -> ToolResult | None:
    """The refusal for a tool call after a stop verdict, else ``None``."""
    reason = run.activity.stop_reason()
    return ToolResult(reason, True) if reason is not None else None


def observed_result(
    run: RunContext, name: str, arguments: JsonObject, result: ToolResult, owner_holds: bool
) -> ToolResult:
    """``result`` judged by the watchdog, with any verdict text appended."""
    verdict = run.activity.observe(
        ObservedCall(name, cast(WatchdogArguments, arguments)),
        ObservedResult(result.text, result.is_error, time.monotonic(), owner_holds, result.pending),
    )
    if verdict.kind == "ok":
        return result
    return replace(
        result,
        text=f"{result.text}\n\n{verdict.text}",
        is_error=result.is_error or verdict.kind == "stop",
    )
