"""Record each refused step as a ``step_refused`` run event (task 387).

One registry wrapper, applied where ``main.tool_registry`` builds the
daemon's tools: every refused tool result passes here carrying its typed
refusal, and the wrapper writes the event in its own transaction before
the result returns to the model. Each distinct refusal key (reason,
categories, title key, title arguments) records at most once per run,
so fifty retries of one blocked action leave one event, not fifty.

A failed write never changes the answer: the tool result is still the
refusal, and the failure is logged at error level with the run, the
reason and the store error. The key is only remembered once the write
lands, so a later retry of the same refusal tries to record it again.
"""

import asyncio
import logging
from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import Handler, JsonObject, ToolRegistry, ToolResult
from maxd.step_refused import RefusalKey, StepRefused

logger = logging.getLogger(__name__)

#: Where one refused step is persisted: the run id and the event. The
#: daemon's sink appends to ``run_events`` in its own transaction and
#: raises the store's error when the write fails.
type RefusalSink = Callable[[str, StepRefused], None]

#: How many runs' recorded keys the wrapper remembers. A run's keys only
#: matter while it can still retry a refusal; past this many runs the
#: oldest run's keys are forgotten rather than held for the daemon's
#: life, at the price of one duplicate event if that run is somehow
#: still going.
_RUNS_REMEMBERED = 512


def recording_refusals(registry: ToolRegistry, sink: RefusalSink) -> ToolRegistry:
    """``registry`` with each refused result recorded before it returns."""
    seen: dict[str, set[RefusalKey]] = {}
    lock = asyncio.Lock()

    def wrap(name: str, handler: Handler) -> Handler:
        async def recorded(run: RunContext, arguments: JsonObject) -> ToolResult:
            result = await handler(run, arguments)
            refusal = result.refusal
            if refusal is None:
                return result
            async with lock:
                keys = seen.get(run.run_id)
                if keys is None:
                    if len(seen) >= _RUNS_REMEMBERED:
                        seen.pop(next(iter(seen)))
                    keys = seen[run.run_id] = set()
                if refusal.key in keys:
                    return result
                try:
                    # Shielded: a stop cancelling this call must not leave
                    # the write half-known, recorded but unremembered.
                    await asyncio.shield(
                        asyncio.to_thread(sink, run.run_id, StepRefused(name, refusal))
                    )
                except Exception as error:
                    logger.error(
                        "step_refused_write_failed",
                        extra={
                            "run_id": run.run_id,
                            "reason": refusal.reason,
                            "error": str(error),
                        },
                    )
                    return result
                keys.add(refusal.key)
            return result

        return recorded

    return registry.wrapped(wrap)
