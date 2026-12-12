"""Small CDP helpers for the browser live view.

The hub in ``maxd.live.browser`` owns capture; these are the raw calls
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


class NoPage(Exception):
    """The watched run has no page to screencast; the watchers show idle."""


async def cdp_send(cdp: CDPSession, method: str, params: dict[str, object]) -> None:
    """Send one CDP command; Playwright types the params dict as unknown."""
    send = cast(
        Callable[[str, dict[str, object]], Awaitable[object]],
        getattr(cdp, "send"),  # noqa: B009 - typed access above
    )
    await send(method, params)


async def cdp_call(cdp: CDPSession, method: str, params: dict[str, object]) -> object:
    """Send one CDP command and return its result."""
    call = cast(
        Callable[[str, dict[str, object]], Awaitable[object]],
        getattr(cdp, "send"),  # noqa: B009 - typed access above
    )
    return await call(method, params)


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
