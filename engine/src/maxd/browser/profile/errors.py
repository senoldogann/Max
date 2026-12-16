"""Refusals of the browser profile work, each with a stable code.

The owner-started routes answer these codes beside the reason, and
the Settings pane shows the reason as written; a code never changes
once the app may have seen it.
"""

from typing import ClassVar

from maxd.browser.driver.types import BrowserDriverError


class CookieImportError(Exception):
    """A cookie import failure with a stable machine-readable code."""

    code: ClassVar[str] = "cookie_import_error"


class ChromeRunningError(CookieImportError):
    """Chrome still holds the source profile, so cookies cannot be copied."""

    code: ClassVar[str] = "chrome_running"


class CookiesNotFoundError(CookieImportError):
    """The source profile has no ``Cookies`` file to import."""

    code: ClassVar[str] = "cookies_not_found"


class CookiesTooLargeError(CookieImportError):
    """A source cookie file is over the import's size cap, so it is not copied.

    A real Chrome cookie store is a few megabytes; anything far past
    that is corrupt or planted, and copying it would fill Max's
    profile and the disk unchecked (PR #418 review).
    """

    code: ClassVar[str] = "cookies_too_large"


class InvalidSourceProfileError(CookieImportError):
    """The named source profile is not a plain profile directory name."""

    code: ClassVar[str] = "invalid_source_profile"


class MaxProfileHeldError(CookieImportError, BrowserDriverError):
    """A Chrome still holds Max's own profile, so it cannot be replaced.

    Also a driver error, so the browser tools report it to the model
    when the runs' session refuses to launch over a held profile.
    """

    code: ClassVar[str] = "max_profile_held"


class ImportStagingLeftError(CookieImportError):
    """An earlier import left profile files in its staging folder."""

    code: ClassVar[str] = "import_staging_left"


class BrowserInUseError(Exception):
    """A run is using the browser, so profile work must wait for it.

    The owner-started import and sign-in window need the profile
    free, but closing the session under a run would take its page
    with it; they answer 409 with this reason instead, and Settings
    shows it. An idle session is closed as before.
    """

    code = "browser_in_use"


class BrowserLessonOpenError(BrowserInUseError):
    """A browser lesson's tab is open, so profile work must wait for it.

    Closing Chrome for the import or a sign-in window would close the
    lesson's tab under the owner (PR #418 review); they answer 409 with
    this reason instead.
    """

    code = "browser_lesson_open"
