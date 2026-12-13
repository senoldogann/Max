"""Bounded shutdown steps for the Chrome session (task 198)."""

import asyncio
import logging
import time
from collections.abc import Awaitable

from playwright.async_api import Error as PlaywrightError

logger = logging.getLogger(__name__)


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
