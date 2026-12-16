"""Owner-started browser profile routes: import sign-ins, sign-in window.

Both routes sit on the protected router behind the Mac's own token
(``require_local_device``, passed in by ``routes.py``), so only the owner's Mac
app can start them; no paired phone, run or tool reaches them. Each
closes the runs' idle browser session first — Chrome holds Max's
profile while it runs — and answers 409 while a run is using the
browser, so no run loses its page under it; the next browser action
relaunches the session on the profile as the route left it. Cookie
values never appear in a
response or a log line: the import answers names, sizes and the count
of cookies Max's Chrome could read back. Both also answer 409 while a
browser lesson's tab is open, and the sign-in route keeps the browser
until the window's Chrome holds the profile (PR #418 review); if that
bounded wait runs out it answers ``opened=false`` with the named reason
``window_hold_timeout``, never a claimed window. A cancelled request
does not free the profile early either: the import, the window open
and the wait for the window to hold the profile run to their end
under the lock before the cancellation is answered (task 715).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.params import Depends
from pydantic import BaseModel, Field

from maxd.api.responses import ChromeImportOut, CopiedFileOut, SignInWindowOut
from maxd.browser.profile.errors import (
    BrowserInUseError,
    ChromeRunningError,
    CookieImportError,
    CookiesNotFoundError,
    InvalidSourceProfileError,
    MaxProfileHeldError,
)
from maxd.browser.profile.holder import profile_holder_pid
from maxd.browser.profile.import_cookies import ImportReport, import_cookies
from maxd.browser.profile.keychain import KeychainMarkerError
from maxd.browser.profile.login import (
    ChromeNotInstalledError,
    InvalidSignInURLError,
    SignInWindowError,
    open_sign_in_window,
    validate_sign_in_url,
)
from maxd.browser.profile.readable import readable_cookie_count
from maxd.browser.service import BrowserErasing, BrowserService

logger = logging.getLogger(__name__)

#: Where the owner's Chrome keeps its profiles on macOS.
DEFAULT_CHROME_SOURCE_DIR = Path.home() / "Library/Application Support/Google/Chrome"
DEFAULT_SOURCE_PROFILE = "Default"
#: How long the readable count may take, a Keychain prompt included.
#: Past it the count is answered as failed once the Chrome it launched
#: has been closed (``profile/readable.py``, task 715), and only then
#: is the browser's lifecycle lock freed for the runs again.
COUNT_TIMEOUT_SECONDS = 120.0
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


type CookieCounter = Callable[[Path], Awaitable[int]]
type SignInOpener = Callable[[Path, str | None], int]
type Importer = Callable[[Path, str, Path], ImportReport]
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
    source_user_data_dir: Path = field(default=DEFAULT_CHROME_SOURCE_DIR)
    counter: CookieCounter = field(default=readable_cookie_count)
    opener: SignInOpener = field(default=open_sign_in_window)
    importer: Importer = field(default=import_cookies)
    count_timeout_seconds: float = COUNT_TIMEOUT_SECONDS
    holder: HolderReader = field(default=profile_holder_pid)
    window_hold_timeout_seconds: float = WINDOW_HOLD_TIMEOUT_SECONDS
    window_hold_poll_seconds: float = WINDOW_HOLD_POLL_SECONDS


def _refusal(status_code: int, error: Exception) -> HTTPException:
    """The refusal as the app reads it: a stable code and the reason."""
    code = getattr(error, "code", "browser_profile_error")
    return HTTPException(status_code=status_code, detail={"code": code, "error": str(error)})


def _import_refusal(error: CookieImportError) -> HTTPException:
    if isinstance(error, (ChromeRunningError, MaxProfileHeldError)):
        return _refusal(409, error)
    if isinstance(error, CookiesNotFoundError):
        return _refusal(404, error)
    if isinstance(error, InvalidSourceProfileError):
        return _refusal(422, error)
    return _refusal(409, error)


async def _to_completion[T](work: Awaitable[T]) -> T:
    """Run ``work`` to its end even if the request awaiting it is cancelled.

    The importer and the window opener run in a thread, which cancelling
    the request does not stop; answering the cancellation at once would
    release the browser's lifecycle lock while the thread still copies
    into the profile or starts Chrome on it, and a second import or a
    run's launch could then race it (task 555, PR #418 follow-up). The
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


async def _import_chrome(actions: BrowserProfileActions, body: ImportChromeBody) -> ChromeImportOut:
    try:
        return await _import_chrome_idle(actions, body)
    except (BrowserInUseError, BrowserErasing) as error:
        raise _refusal(409, error) from error


async def _import_chrome_idle(
    actions: BrowserProfileActions, body: ImportChromeBody
) -> ChromeImportOut:
    async with actions.browser.profile_work(actions.lesson_open):
        try:
            report = await _to_completion(
                asyncio.to_thread(
                    actions.importer,
                    actions.source_user_data_dir,
                    body.source_profile,
                    actions.max_user_data_dir,
                )
            )
        except CookieImportError as error:
            raise _import_refusal(error) from error
        try:
            async with asyncio.timeout(actions.count_timeout_seconds):
                readable = await actions.counter(actions.max_user_data_dir)
        except Exception as error:
            logger.warning("chrome_import_count_failed", extra={"error": str(error)})
            raise HTTPException(
                status_code=500,
                detail={
                    "code": "readable_count_failed",
                    "error": "the sign-ins were imported, but Max's Chrome could not "
                    f"be opened to count the cookies it can read: {error}",
                },
            ) from error
    logger.info(
        "chrome_import_done",
        extra={
            "source_profile": report.source_profile,
            "readable_cookies": readable,
        },
    )
    return ChromeImportOut(
        source_profile=report.source_profile,
        readable_cookies=readable,
        copied=[CopiedFileOut(name=file.name, byte_size=file.byte_size) for file in report.copied],
        staging_left=report.staging_left,
    )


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
        return await _import_chrome(actions, body)

    @protected.post("/v1/browser/sign-in-window", dependencies=gates)
    async def sign_in_window(body: SignInWindowBody) -> SignInWindowOut:
        return await _open_sign_in_window(actions, body)
