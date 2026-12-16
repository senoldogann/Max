"""Small CDP helpers for the browser live view.

``maxd.live.browser_capture`` owns capture; these are the raw calls
behind its screencast start, stop and teardown.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import cast

from playwright.async_api import CDPSession
from playwright.async_api import Error as PlaywrightError

logger = logging.getLogger(__name__)

# Each teardown step gets this long before capture stop gives up on it, so
# a page that no longer answers cannot stall unsubscribe or shutdown.
STOP_TIMEOUT_SECONDS = 0.5

# Every CDP call is bounded: the hub watchdog and subscribe/unsubscribe
# await these under the hub lock, so a page that never answers would
# block other watchers and shutdown (task 745). Callers with a longer
# legitimate wait (a screenshot) pass their own bound.
CDP_TIMEOUT_SECONDS = 2.0


class NoPage(Exception):
    """The watched run has no page to screencast; the watchers show idle."""


async def cdp_send(
    cdp: CDPSession,
    method: str,
    params: dict[str, object],
    timeout_s: float = CDP_TIMEOUT_SECONDS,
) -> None:
    """Send one CDP command; Playwright types the params dict as unknown."""
    await cdp_call(cdp, method, params, timeout_s)


async def cdp_call(
    cdp: CDPSession,
    method: str,
    params: dict[str, object],
    timeout_s: float = CDP_TIMEOUT_SECONDS,
) -> object:
    """Send one CDP command and return its result.

    A timeout raises ``PlaywrightError``, the failure every caller
    already handles for a page that stopped answering.
    """
    call = cast(
        Callable[[str, dict[str, object]], Awaitable[object]],
        getattr(cdp, "send"),  # noqa: B009 - typed access above
    )
    try:
        async with asyncio.timeout(timeout_s):
            return await call(method, params)
    except TimeoutError as error:
        raise PlaywrightError(f"CDP {method} timed out after {timeout_s:g} seconds") from error


def _page_already_closed(error: PlaywrightError) -> bool:
    """Whether the error just means the page/context/browser is already gone.

    A run's tab closing under the screencast (task 138) makes the stop and
    detach calls fail this way; that is expected, not a warning.
    """
    text = str(error).lower()
    return "has been closed" in text or "session closed" in text or "target closed" in text


async def stop_step(event: str, work: Awaitable[None]) -> None:
    """Run one capture-teardown step, bounded and quiet about closed pages."""
    try:
        async with asyncio.timeout(STOP_TIMEOUT_SECONDS):
            await work
    except TimeoutError:
        logger.warning(event, extra={"error": "timed out"})
    except PlaywrightError as error:
        level = logging.DEBUG if _page_already_closed(error) else logging.WARNING
        logger.log(level, event, extra={"error": str(error)})
