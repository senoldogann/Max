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

import logging
from collections.abc import Callable
from contextvars import ContextVar, Token
from functools import partial

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import Handler, JsonObject, ToolRegistry, ToolResult
from maxd.step_refused import StepRefusal, StepRefused

logger = logging.getLogger(__name__)

#: Where one refused step is persisted: the run id and the event. The
#: daemon's sink appends to ``run_events`` in its own transaction and
#: raises the store's error when the write fails.
type RefusalSink = Callable[[str, StepRefused], None]


type RefusalWrites = tuple[Callable[[], None], ...]
type _RefusalBatch = tuple[RunContext, list[Callable[[], None]]] | None
_batch: ContextVar[_RefusalBatch] = ContextVar("refusal_batch", default=None)


def begin_refusals(run: RunContext) -> Token[_RefusalBatch]:
    return _batch.set((run, []))


def take_refusals() -> RefusalWrites:
    batch = _batch.get()
    if batch is None:
        return ()
    writes = tuple(batch[1])
    batch[1].clear()
    return writes


def end_refusals(token: Token[_RefusalBatch]) -> RefusalWrites:
    writes = take_refusals()
    _batch.reset(token)
    return writes


def stage_refusal(run: RunContext, write: Callable[[], None]) -> bool:
    batch = _batch.get()
    if batch is None or batch[0] is not run:
        return False
    batch[1].append(write)
    return True


def write_refusals(writes: RefusalWrites) -> None:
    for write in writes:
        write()


def recording_refusals(registry: ToolRegistry, sink: RefusalSink) -> ToolRegistry:
    """``registry`` with each refused result recorded before it returns."""

    def record(run: RunContext, name: str, refusal: StepRefusal) -> None:
        # The ordered writer also runs the deduplication, so the next
        # refusal can retry a failure before it checks the key.
        if not run.activity.claim_refusal_key(refusal.key):
            return
        try:
            sink(run.run_id, StepRefused(name, refusal))
        except Exception as error:
            run.activity.release_refusal_key(refusal.key)
            logger.error(
                "step_refused_write_failed",
                extra={"run_id": run.run_id, "reason": refusal.reason, "error": str(error)},
            )

    def wrap(name: str, handler: Handler) -> Handler:
        async def recorded(run: RunContext, arguments: JsonObject) -> ToolResult:
            result = await handler(run, arguments)
            refusal = result.refusal
            if refusal is not None:
                write = partial(record, run, name, refusal)
                if not stage_refusal(run, write):
                    await run.activity.step_writes.submit(write)
            return result

        return recorded

    return registry.wrapped(wrap)
