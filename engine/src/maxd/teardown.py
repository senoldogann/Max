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
