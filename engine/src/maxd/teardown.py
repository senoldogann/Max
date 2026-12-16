"""Teardown steps that finish even when their caller is cancelled.

A cleanup that awaits its steps inline loses the remaining ones to a
cancellation: the first await raises, the rest never run, and whatever
they were releasing (a CDP session, a driver process, a tab) stays
behind with no reference left to retry from. ``finish_teardown`` runs
the steps as their own task and waits for it through any number of
cancellations of the caller, so every step runs; the caller then sees
its cancellation. Each step still needs its own bound, or a peer that
never answers stalls the caller instead.
"""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any, cast

logger = logging.getLogger(__name__)

#: How long a cancelled caller waits for a start still in flight before
#: handing the handle's cleanup to the start's own completion (task 724).
CANCELLED_START_GRACE_SECONDS = 5.0
#: Abandoned starts and their cleanups, held until they end.
_ORPHANS: set[asyncio.Future[Any]] = set()


async def finish_teardown[T](
    work: Coroutine[Any, Any, T],
    *,
    pending: BaseException | None = None,
    on_failure: Callable[[BaseException], None] | None = None,
) -> T:
    """Run teardown ``work`` to completion, then re-raise a cancellation.

    ``pending`` is the error the caller is already unwinding with, when
    the teardown is its cleanup: a teardown failure then never replaces
    a pending cancellation, and the caller re-raises ``pending`` itself
    once this returns. A cancellation delivered while waiting wins over
    ``pending`` and over a teardown failure, which is reported through
    ``on_failure`` (logged by default) instead of raised. With no
    cancellation involved, a teardown failure raises as it would have
    inline. The caller's cancel count is never touched: no
    ``uncancel()``, so an ``asyncio.timeout`` around the caller still
    converts its own expiry, and only its own, to ``TimeoutError``.
    The work's own result is returned, so a teardown that reports
    whether it finished (a browser close) keeps that status through
    a cancellation-proof wait (task 724, finding 1).
    """
    # asyncio.wait never cancels the teardown task and never raises its
    # exception, so the wait needs no shield.
    teardown = asyncio.ensure_future(work)
    cancelled = False
    while not teardown.done():
        try:
            await asyncio.wait((teardown,))
        except asyncio.CancelledError:
            cancelled = True
    error: BaseException | None = None
    if teardown.cancelled():
        error = asyncio.CancelledError("teardown was cancelled")
    elif (failure := teardown.exception()) is not None:
        error = failure
    if cancelled:
        if error is not None:
            _report(error, on_failure)
        raise asyncio.CancelledError
    if error is not None:
        if isinstance(pending, asyncio.CancelledError):
            _report(error, on_failure)
            # No result exists; the caller re-raises ``pending`` and
            # never reads this.
            return cast(T, None)
        raise error
    return teardown.result()


def _report(error: BaseException, on_failure: Callable[[BaseException], None] | None) -> None:
    if on_failure is not None:
        on_failure(error)
    else:
        logger.warning("teardown_failed", extra={"error": str(error)})


async def start_or_cleanup[T](
    work: Coroutine[Any, Any, T],
    cleanup: Callable[[T], Coroutine[Any, Any, Any]],
) -> T:
    """Start something whose handle only exists once ``work`` returns.

    Provisional ownership (task 724, finding 2): the start runs to
    completion even when the caller is cancelled, because cancelling
    the wait would lose the handle — a driver process, a tab, a CDP
    session — that the start may already have created. When the
    caller was cancelled, ``cleanup`` releases the handle that
    arrived and the cancellation then propagates; when the start
    itself failed, its error propagates (under the cancellation, if
    both happened). Without a cancellation this is a plain await.

    A cancelled caller waits for the start at most
    ``CANCELLED_START_GRACE_SECONDS``: a start that never answers must
    not stall Stop or shutdown. Past the grace the start is handed to
    :func:`_clean_when_done`, which releases its handle whenever it
    arrives, and the cancellation propagates at once.
    """
    starting = asyncio.ensure_future(work)
    loop = asyncio.get_running_loop()
    deadline: float | None = None
    while not starting.done():
        remaining = None if deadline is None else deadline - loop.time()
        if remaining is not None and remaining <= 0:
            _clean_when_done(starting, cleanup)
            raise asyncio.CancelledError
        try:
            await asyncio.wait((starting,), timeout=remaining)
        except asyncio.CancelledError:
            if deadline is None:
                deadline = loop.time() + CANCELLED_START_GRACE_SECONDS
    cancelled = deadline is not None
    if starting.cancelled():
        raise asyncio.CancelledError
    failure = starting.exception()
    if cancelled:
        if failure is None:
            await finish_teardown(cleanup(starting.result()), pending=asyncio.CancelledError())
        raise asyncio.CancelledError from failure
    if failure is not None:
        raise failure
    return starting.result()


def _clean_when_done[T](
    starting: asyncio.Future[T], cleanup: Callable[[T], Coroutine[Any, Any, Any]]
) -> None:
    """Release a late start's handle when it arrives; nothing is left behind.

    The start and its cleanup are held in ``_ORPHANS`` until they end,
    so neither is garbage-collected mid-flight.
    """
    logger.warning("start_abandoned_on_cancel")
    _ORPHANS.add(starting)

    def arrived(done: asyncio.Future[T]) -> None:
        _ORPHANS.discard(done)
        if done.cancelled() or done.exception() is not None:
            return
        cleaning = asyncio.ensure_future(cleanup(done.result()))
        _ORPHANS.add(cleaning)
        cleaning.add_done_callback(_cleaned)

    starting.add_done_callback(arrived)


def _cleaned(cleaning: asyncio.Future[Any]) -> None:
    _ORPHANS.discard(cleaning)
    if not cleaning.cancelled() and (error := cleaning.exception()) is not None:
        logger.warning("start_cleanup_failed", extra={"error": str(error)})
