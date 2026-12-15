"""Record each refused step as a ``step_refused`` run event (task 387).

One registry wrapper, applied where ``main.tool_registry`` builds the
daemon's tools: every refused tool result passes here carrying its typed
refusal, and the wrapper writes the event in its own transaction before
the result returns to the model. Each distinct refusal key (reason,
categories, title key, title arguments) records at most once per run,
so fifty retries of one blocked action leave one event, not fifty. The
keys live on the run (``RunActivity``), shared with the refusals dispatch
makes before a handler runs (review 529 r4, L2).

A failed write never changes the answer: the tool result is still the
refusal, and the failure is logged at error level with the run, the
reason and the store error. A key whose write failed is released, so a
later retry of the same refusal tries to record it again.
"""

import asyncio
import logging
from collections.abc import Callable

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import Handler, JsonObject, ToolRegistry, ToolResult
from maxd.step_refused import StepRefused

logger = logging.getLogger(__name__)

#: Where one refused step is persisted: the run id and the event. The
#: daemon's sink appends to ``run_events`` in its own transaction and
#: raises the store's error when the write fails.
type RefusalSink = Callable[[str, StepRefused], None]


def recording_refusals(registry: ToolRegistry, sink: RefusalSink) -> ToolRegistry:
    """``registry`` with each refused result recorded before it returns."""
    lock = asyncio.Lock()

    def wrap(name: str, handler: Handler) -> Handler:
        async def recorded(run: RunContext, arguments: JsonObject) -> ToolResult:
            result = await handler(run, arguments)
            refusal = result.refusal
            if refusal is None:
                return result
            async with lock:
                # The run's own key set, shared with dispatch's refusals, so one key
                # records once per run whichever refused it (review 529 r4, L2).
                if not run.activity.claim_refusal_key(refusal.key):
                    return result
                try:
                    # Shielded: a stop cancelling this call must not leave
                    # the write half-known, recorded but unremembered.
                    await asyncio.shield(
                        asyncio.to_thread(sink, run.run_id, StepRefused(name, refusal))
                    )
                except Exception as error:
                    run.activity.release_refusal_key(refusal.key)
                    logger.error(
                        "step_refused_write_failed",
                        extra={
                            "run_id": run.run_id,
                            "reason": refusal.reason,
                            "error": str(error),
                        },
                    )
                    return result
            return result

        return recorded

    return registry.wrapped(wrap)
