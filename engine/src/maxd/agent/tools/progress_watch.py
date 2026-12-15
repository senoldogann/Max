"""Wire the progress watchdog into the shared tool dispatch (task 339).

Every result a handler returns is judged by ``observe`` against the run's
history. A nudge or an ask is appended to that result, so the next thing
the model reads carries it. A stop ends the run at once through the
launcher's stop path (task 370): the result becomes an error carrying
the reason, later calls are refused, and the apps show ``no_progress``.

The judging moment and whether the owner holds the run's live view are
stamped here (task 381): the watchdog itself stays pure, and a surface
call judged while the owner holds is parked rather than counted.
"""

import logging
import time
from dataclasses import replace
from typing import cast

from maxd.agent.progress import ObservedCall, ObservedResult
from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.json_types import JsonObject as WatchdogArguments

logger = logging.getLogger(__name__)


def stop_refusal(run: RunContext) -> ToolResult | None:
    """The refusal for a tool call after a stop verdict, else ``None``."""
    reason = run.activity.stop_reason()
    return ToolResult(reason, True) if reason is not None else None


def observed_result(
    run: RunContext, name: str, arguments: JsonObject, result: ToolResult, owner_holds: bool
) -> ToolResult:
    """``result`` judged by the watchdog, with any verdict text appended."""
    verdict, first_stop = run.activity.observe(
        ObservedCall(name, cast(WatchdogArguments, arguments)),
        ObservedResult(result.text, result.is_error, time.monotonic(), owner_holds, result.pending),
    )
    if first_stop:
        # Tools and counts only, never arguments; logged once, at the verdict.
        logger.warning(
            "run_stopped_no_progress", extra={"run_id": run.run_id, "reason": verdict.text}
        )
    if verdict.kind == "ok":
        return result
    return replace(
        result,
        text=f"{result.text}\n\n{verdict.text}",
        is_error=result.is_error or verdict.kind == "stop",
    )
