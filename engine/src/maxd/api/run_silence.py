"""The silence watch over one run's provider stream (task 339).

A run that produces no output while no tool is working for the silence
limit is stalled, not thinking: the watch raises ``SilenceTimeout`` and
the run fails with that reason. Time with a tool working does not count,
and neither does an approval wait (the owner's decision time, a lead
decision) — both pause the accumulation rather than resetting it, and any
provider event resets it outright.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, AsyncIterator, Callable

from maxd.agent.run_context import RunActivity
from maxd.providers.base import ProviderEvent

logger = logging.getLogger(__name__)


class SilenceTimeout(Exception):
    """The run produced no output and no tool worked for the whole limit."""


async def watched_events(
    stream: AsyncIterator[ProviderEvent],
    activity: RunActivity,
    approval_waiting: Callable[[], bool],
    limit_seconds: float,
) -> AsyncGenerator[ProviderEvent]:
    """``stream`` with the silence watch; closing this closes ``stream``.

    The next event is awaited in slices so tool and approval state are
    re-read while waiting: a tool that starts mid-silence pauses the
    count, and one that ends resumes it where it left off.
    """
    iterator = stream.__aiter__()
    poll_seconds = min(5.0, limit_seconds / 4)
    silent_for = 0.0
    pending: asyncio.Task[ProviderEvent] | None = None
    try:
        while True:
            pending = asyncio.ensure_future(iterator.__anext__())
            while not pending.done():
                before = asyncio.get_running_loop().time()
                done, _ = await asyncio.wait({pending}, timeout=poll_seconds)
                if done:
                    break
                elapsed = asyncio.get_running_loop().time() - before
                if not activity.tool_working() and not approval_waiting():
                    silent_for += elapsed
                    if silent_for >= limit_seconds:
                        raise SilenceTimeout
            # The read is over: what it ended with goes to the caller, so
            # the exit below has nothing left of it to cancel or to log.
            finished, pending = pending, None
            try:
                event = finished.result()
            except StopAsyncIteration:
                return
            silent_for = 0.0
            yield event
    finally:
        if pending is not None:
            if pending.done():
                _read_abandoned(pending)
            else:
                # Read from a callback, so the read's failure is retrieved
                # even when the wait below is itself cancelled.
                pending.add_done_callback(_read_abandoned)
                pending.cancel()
                # Wait without awaiting the task itself: an outer
                # cancellation landing here must propagate, not be
                # swallowed as the pending task's own cancellation.
                await asyncio.wait({pending})
        if isinstance(stream, AsyncGenerator):
            await stream.aclose()


def _read_abandoned(pending: asyncio.Task[ProviderEvent]) -> None:
    """Read what an abandoned read ended with, so it is never left unretrieved.

    The watch has already decided this run's outcome, so a provider cleanup
    failure is logged, not raised over it.
    """
    if pending.cancelled():
        return
    failure = pending.exception()
    if failure is not None and not isinstance(failure, StopAsyncIteration):
        logger.warning(
            "silence_watch_pending_failed",
            extra={"error": type(failure).__name__},
            exc_info=failure,
        )
