"""Owner-started browser sign-in window and the retired import route.

The Mac-only import endpoint refuses before doing work on any profile.
The sign-in window closes an idle session, refuses while a run or lesson
uses the browser and holds the lifecycle lock until Chrome takes the
profile or the bounded wait ends. A cancelled request keeps the lock
until its work finishes (task 715).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field

from maxd.api.responses import ChromeImportOut, SignInWindowOut
from maxd.browser.profile.errors import (
    BrowserInUseError,
    CookieImportError,
    MaxProfileHeldError,
)
from maxd.browser.profile.holder import profile_holder_pid
from maxd.browser.profile.keychain import KeychainMarkerError
from maxd.browser.profile.login import (
    ChromeNotInstalledError,
    InvalidSignInURLError,
    SignInWindowError,
    open_sign_in_window,
    validate_sign_in_url,
)
from maxd.browser.service import BrowserErasing, BrowserService

logger = logging.getLogger(__name__)

DEFAULT_SOURCE_PROFILE = "Default"
#: How long the sign-in route keeps the browser's lifecycle lock after
#: starting the window, waiting for its Chrome to hold the profile, and how
#: often it looks.
WINDOW_HOLD_TIMEOUT_SECONDS = 10.0
WINDOW_HOLD_POLL_SECONDS = 0.05
#: The named reason the sign-in route answers with ``opened=false`` when
#: the window's Chrome never holds the profile within the hold timeout.
WINDOW_HOLD_TIMEOUT_REASON = "window_hold_timeout"


class ImportChromeBody(BaseModel):
    """Body of POST /v1/browser/import-chrome."""

    source_profile: str = Field(default=DEFAULT_SOURCE_PROFILE, max_length=128)


class SignInWindowBody(BaseModel):
    """Body of POST /v1/browser/sign-in-window."""

    url: str | None = Field(default=None, max_length=2048)


type SignInOpener = Callable[[Path, str | None], int]
type HolderReader = Callable[[Path], int | None]


@dataclass(frozen=True, slots=True)
class BrowserProfileActions:
    """The profile work behind the routes, injectable for tests."""

    browser: BrowserService
    max_user_data_dir: Path
    #: Whether a browser lesson's tab is open; profile work refuses then.
    #: Required, with no default, so wiring that forgets it fails loudly
    #: instead of silently skipping the lesson check (PR #418 follow-up).
    lesson_open: Callable[[], bool]
    opener: SignInOpener = field(default=open_sign_in_window)
    holder: HolderReader = field(default=profile_holder_pid)
    window_hold_timeout_seconds: float = WINDOW_HOLD_TIMEOUT_SECONDS
    window_hold_poll_seconds: float = WINDOW_HOLD_POLL_SECONDS


def _refusal(status_code: int, error: Exception) -> HTTPException:
    """The refusal as the app reads it: a stable code and the reason."""
    code = getattr(error, "code", "browser_profile_error")
    return HTTPException(status_code=status_code, detail={"code": code, "error": str(error)})


async def _to_completion[T](work: Awaitable[T]) -> T:
    """Run ``work`` to its end even if the request awaiting it is cancelled.

    The window opener runs in a thread, which cancelling the request
    does not stop. Hold the lifecycle lock until the work finishes so
    a run never launches over a sign-in window that is still starting. The
    cancellation is remembered and re-raised only once the work has
    finished, so the lock is held until then; a failure of work nobody
    is waiting for any more is retrieved and dropped with it.
    """
    task = asyncio.ensure_future(work)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    if cancelled:
        if not task.cancelled():
            task.exception()
        raise asyncio.CancelledError
    return task.result()


async def _open_sign_in_window(
    actions: BrowserProfileActions, body: SignInWindowBody
) -> SignInWindowOut:
    try:
        url = validate_sign_in_url(body.url)
    except InvalidSignInURLError as error:
        raise _refusal(422, error) from error
    try:
        async with actions.browser.profile_work(actions.lesson_open):
            pid = await _open_sign_in_window_idle(actions, url)
            reason = await _to_completion(_await_window_hold(actions, pid))
    except (BrowserInUseError, BrowserErasing) as error:
        raise _refusal(409, error) from error
    return SignInWindowOut(opened=reason is None, reason=reason)


async def _open_sign_in_window_idle(actions: BrowserProfileActions, url: str | None) -> int:
    try:
        return await _to_completion(
            asyncio.to_thread(actions.opener, actions.max_user_data_dir, url)
        )
    except InvalidSignInURLError as error:
        raise _refusal(422, error) from error
    except MaxProfileHeldError as error:
        raise _refusal(409, error) from error
    except ChromeNotInstalledError as error:
        raise _refusal(503, error) from error
    except (SignInWindowError, KeychainMarkerError) as error:
        raise _refusal(409, error) from error


async def _await_window_hold(actions: BrowserProfileActions, pid: int) -> str | None:
    """Keep the lifecycle lock until the window's Chrome holds the profile.

    ``Popen`` returns before Chrome writes ``SingletonLock``; a browser
    action in that gap would launch the runs' Chrome on the same profile
    (PR #418 review). Once a pid holds it, ``session()`` refuses to launch
    over it. Bounded: a window that never takes the lock (it failed to
    start) frees the browser after ``window_hold_timeout_seconds`` and
    the route answers ``opened=false`` with the returned reason
    ``window_hold_timeout`` — it must not claim a window opened that may
    never have started (PR #418 follow-up). ``None`` means held.
    """
    try:
        async with asyncio.timeout(actions.window_hold_timeout_seconds):
            while True:
                try:
                    held = await asyncio.to_thread(actions.holder, actions.max_user_data_dir)
                except CookieImportError:
                    # Unreadable counts as held: ``session()`` refuses too.
                    return None
                if held is not None:
                    if held != pid:
                        logger.warning("sign_in_window_other_holder", extra={"pid": pid})
                    return None
                await asyncio.sleep(actions.window_hold_poll_seconds)
    except TimeoutError:
        logger.warning(
            "sign_in_window_hold_timeout",
            extra={"pid": pid, "timeout_seconds": actions.window_hold_timeout_seconds},
        )
        return WINDOW_HOLD_TIMEOUT_REASON


def register_browser_profile(
    protected: APIRouter,
    actions: BrowserProfileActions,
    dependencies: Sequence[Depends] = (),
) -> None:
    """Register the owner-started browser profile routes behind ``dependencies``."""
    gates = list(dependencies)

    @protected.post("/v1/browser/import-chrome", dependencies=gates)
    async def import_chrome(body: ImportChromeBody) -> ChromeImportOut:
        # Preserve the protected wire contract for older apps, but do not
        # enter profile_work: even closing the idle session is unnecessary.
        raise HTTPException(
            status_code=409,
            detail={
                "code": "chrome_sign_in_import_unavailable",
                "error": (
                    "Chrome sign-ins can't be imported. Choose Open sign-in window "
                    "to sign in directly in Max's browser."
                ),
            },
        )

    @protected.post("/v1/browser/sign-in-window", dependencies=gates)
    async def sign_in_window(body: SignInWindowBody) -> SignInWindowOut:
        return await _open_sign_in_window(actions, body)
