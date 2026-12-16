"""How many cookies Chrome can read from Max's profile.

The check that ends an import of the owner's sign-ins: the imported
cookies are encrypted with the key Chrome keeps in the Keychain, so
this launch is when macOS may ask whether Chrome may use it. Only the
count leaves this module — cookie names and values are never read,
returned or logged.

Ported from Dot's ``browser/readable.py`` (c72dfdb3e), adapted to
Max's ``launch_context``: the profile opens headless in a Chrome of
its own, whatever the runs' session is doing, and is closed again.

The launch and the close run to their end even when the caller stops
waiting — the import's count limit, or a cancelled request: cancelling
the launch mid-flight could leave the headless Chrome it then finished
starting on Max's profile with nobody to close it, and every later run
refused ``max_profile_held`` (task 715). The cancellation is answered
only once that Chrome is closed.
"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol, cast

from maxd.browser.driver.types import BrowserConfig


class CookieContext(Protocol):
    """The slice of a Playwright context the count needs."""

    async def cookies(self) -> list[dict[str, object]]:
        """Every cookie Chrome could read; only the length is used."""
        ...

    async def close(self) -> None:
        """Close the context."""
        ...


class Stoppable(Protocol):
    """The slice of Playwright the count needs."""

    async def stop(self) -> None:
        """Stop the driver."""
        ...


#: Opens a profile and answers the driver and its context, as
#: ``launch_context`` does. Tests inject a fixture profile's launcher.
type ContextLauncher = Callable[[BrowserConfig], Awaitable[tuple[Stoppable, CookieContext]]]


async def count_context_cookies(context: CookieContext) -> int:
    """How many cookies Chrome read into ``context``; values stay unread."""
    return len(await context.cookies())


async def _to_completion[T](work: Awaitable[T]) -> tuple[T, bool]:
    """``work``'s result and whether the caller was cancelled meanwhile.

    The work runs to its end under a shield; a cancellation is
    remembered, not acted on, so the caller can finish its cleanup
    before answering it. A failure of the work itself still raises.
    """
    task = asyncio.ensure_future(work)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
        except Exception:
            break
    return task.result(), cancelled


async def _close(playwright: Stoppable, context: CookieContext) -> None:
    try:
        await context.close()
    finally:
        await playwright.stop()


async def readable_cookie_count(
    user_data_dir: Path,
    *,
    channel: str | None = "chrome",
    launcher: ContextLauncher | None = None,
) -> int:
    """Open ``user_data_dir`` headless and count the cookies Chrome can read.

    Production passes the branded Chrome channel, so the count is read
    under the same keychain mode the marker records; the caller must
    have closed the runs' session first, as Chrome holds a profile
    while it runs.
    """
    if launcher is None:
        # Imported here: launch reads the keychain marker from this
        # package, so a top-level import would be a cycle.
        from maxd.browser.driver.launch import launch_context

        launcher = cast(ContextLauncher, launch_context)
    config = BrowserConfig(
        profile_dir=user_data_dir,
        runs_dir=user_data_dir,
        channel=channel,
        headless=True,
    )
    (playwright, context), cancelled = await _to_completion(launcher(config))
    try:
        if cancelled:
            raise asyncio.CancelledError
        return await count_context_cookies(context)
    finally:
        _, close_cancelled = await _to_completion(_close(playwright, context))
        if close_cancelled:
            raise asyncio.CancelledError
