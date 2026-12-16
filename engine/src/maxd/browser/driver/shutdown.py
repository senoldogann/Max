"""Bounded shutdown steps for the Chrome session (tasks 198, 502)."""

import asyncio
import logging
import time
from collections.abc import Awaitable

from playwright.async_api import BrowserContext, CDPSession, Playwright
from playwright.async_api import Error as PlaywrightError

logger = logging.getLogger(__name__)

#: Shutdown budget (task 198): each step bounded, so a wedged Chrome
#: cannot hold maxd's exit hostage (clean close: 0.8-2.8 s).
CONTEXT_CLOSE_TIMEOUT_SECONDS = 5.0
DRIVER_STOP_TIMEOUT_SECONDS = 1.0


async def bounded_step(step: str, work: Awaitable[None], timeout: float) -> bool:
    """Run one shutdown step, giving up (loudly) after ``timeout`` seconds.

    Returns whether the step is proven done: a timeout, or an error
    from the peer, leaves the handle's state unknown, so it reports
    incomplete rather than completion (task 724, finding 1). The
    caller still attempts every remaining step either way."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            await work
    except TimeoutError:
        logger.warning(
            "browser_close_step_timeout",
            extra={"step": step, "timeout_seconds": timeout},
        )
        return False
    except PlaywrightError as error:
        # The peer refused or is gone; either way this handle is not
        # proven closed, so the close as a whole stays incomplete.
        logger.warning(
            "browser_close_step_failed",
            extra={"step": step, "error": str(error)},
        )
        return False
    logger.debug(
        "browser_close_step_done",
        extra={
            "step": step,
            "duration_ms": round((time.monotonic() - started) * 1000, 3),
        },
    )
    return True


async def close_context_and_driver(
    context: BrowserContext | None,
    playwright: Playwright | None,
    cdp: CDPSession | None = None,
) -> bool:
    """Detach the browser CDP session, close the context, stop the driver.

    Each step is bounded and every step is attempted, whatever the
    ones before it did. Returns whether both handles that hold the
    profile and the driver process — the context and Playwright —
    are proven closed; the CDP detach is attempted but does not
    decide it, because a detached-or-not session holds neither
    (task 724, finding 1). Run through ``finish_teardown`` by the
    session: the references are already cleared by then, so a
    cancellation of the caller must not skip the driver stop and
    leave its process behind.
    """
    if cdp is not None:
        await bounded_step("browser_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)
    # The context close takes every page with it, so no per-tab round trips.
    context_closed = context is None or await bounded_step(
        "context_close", context.close(), CONTEXT_CLOSE_TIMEOUT_SECONDS
    )
    driver_stopped = playwright is None or await bounded_step(
        "driver_stop", playwright.stop(), DRIVER_STOP_TIMEOUT_SECONDS
    )
    return context_closed and driver_stopped
