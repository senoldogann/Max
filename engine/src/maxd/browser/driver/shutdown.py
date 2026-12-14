"""Bounded shutdown steps for the Chrome session (tasks 198, 502, 554)."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from playwright.async_api import Browser, BrowserContext, CDPSession, Page, Playwright
from playwright.async_api import Error as PlaywrightError

logger = logging.getLogger(__name__)

#: Shutdown budget (task 198): each step bounded, so a wedged Chrome
#: cannot hold maxd's exit hostage (clean close: 0.8-2.8 s).
CONTEXT_CLOSE_TIMEOUT_SECONDS = 5.0
DRIVER_STOP_TIMEOUT_SECONDS = 1.0


async def bounded_step(step: str, work: Awaitable[None], timeout: float) -> None:
    """Run one shutdown step, giving up (loudly) after ``timeout`` seconds."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            await work
    except TimeoutError:
        logger.warning(
            "browser_close_step_timeout",
            extra={"step": step, "timeout_seconds": timeout},
        )
    except PlaywrightError as error:
        # A crash already took the browser; there is nothing left to close.
        logger.debug(
            "browser_close_step_failed",
            extra={"step": step, "error": str(error)},
        )
    else:
        logger.debug(
            "browser_close_step_done",
            extra={
                "step": step,
                "duration_ms": round((time.monotonic() - started) * 1000, 3),
            },
        )


async def close_chrome(
    browser: Browser | None,
    context: BrowserContext | None,
    playwright: Playwright | None,
    cdp: CDPSession | None,
    owned_pages: tuple[Page, ...],
    close_pages: Callable[[tuple[Page, ...]], Awaitable[None]],
) -> None:
    """Let go of one Chrome, bounded at every step.

    Detach the browser CDP session first. Owner mode (``browser`` set,
    task 554): close only the tabs Max opened, then detach — the owner's
    Chrome and its other tabs stay open. Own mode: the context close
    takes every page with it, so no per-tab round trips. The driver
    stops either way. Run through ``finish_teardown`` by the session:
    the references are already cleared by then, so a cancellation of
    the caller must not skip the driver stop and leave its process
    behind (task 502).
    """
    if cdp is not None:
        await bounded_step("browser_cdp_detach", cdp.detach(), DRIVER_STOP_TIMEOUT_SECONDS)
    if browser is not None:
        await bounded_step(
            "owned_tabs_close", close_pages(owned_pages), CONTEXT_CLOSE_TIMEOUT_SECONDS
        )
        await bounded_step("browser_detach", browser.close(), CONTEXT_CLOSE_TIMEOUT_SECONDS)
    elif context is not None:
        await bounded_step("context_close", context.close(), CONTEXT_CLOSE_TIMEOUT_SECONDS)
    if playwright is not None:
        await bounded_step("driver_stop", playwright.stop(), DRIVER_STOP_TIMEOUT_SECONDS)
