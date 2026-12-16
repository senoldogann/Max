"""How a Playwright failure reads in a browser tool's result and in the log.

The driver and the browser tools both report through here, so the helper sits
with the browser and the tools import it, never the other way round.
"""

import logging

from playwright._impl._errors import TargetClosedError
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.browser.driver.types import (
    BrowserClosedError,
    NavigationTimeoutError,
    StaleRefError,
    TargetNotActionableError,
)
from maxd.tool_steps import ToolStepError

# The line is the tools' ``browser_tool_failed``, whichever layer met the
# failure, so it is logged under the tools' logger name.
_LOG = logging.getLogger("maxd.agent.tools.browser")

_CLOSED_REASON = "browser closed before the operation finished"


def is_closed(reason: str) -> bool:
    """Whether ``reason`` (from ``log_browser_failure``) is the closed-browser one."""
    return reason == _CLOSED_REASON


def failure_code(error: BaseException) -> ToolStepError:
    """The closed diagnostics code for one browser failure."""
    if isinstance(error, (BrowserClosedError, TargetClosedError)):
        return "target_closed"
    if isinstance(error, (TimeoutError, PlaywrightTimeoutError, NavigationTimeoutError)):
        return "timeout"
    if isinstance(error, (StaleRefError, TargetNotActionableError)):
        return "not_found"
    raw = str(error).casefold()
    if "not found" in raw or "no element" in raw or "not attached" in raw:
        return "not_found"
    return "other"


def log_browser_failure(tool: str, error: PlaywrightError | TimeoutError) -> str:
    # Playwright's raw exception can include a typed value or a URL query. Preserve
    # the traceback frames and a safe cause without copying those values into logs.
    raw = str(error).casefold()
    if "executable doesn't exist" in raw or "executable not found" in raw:
        reason = "Chromium executable unavailable"
    elif isinstance(error, TimeoutError) and not isinstance(error, PlaywrightError):
        # The builtin one is our own wait_for bound expiring (task 327
        # round 7); Playwright's TimeoutError is an Error, not this.
        reason = "browser did not answer in time"
    elif isinstance(error, TargetClosedError):
        # By type, never by text (task 327 round 8): a page can make an
        # ordinary failure carry "has been closed" (for example by
        # overriding HTMLInputElement[Symbol.hasInstance] to throw it
        # while check_file_input runs), and the model then got the
        # closed result and its navigate hint for a live browser.
        # TargetClosedError is not re-exported by playwright.async_api
        # in 1.65.3, so it comes from the private module Playwright's
        # own connection code raises it from.
        reason = _CLOSED_REASON
    elif "timeout" in raw or "timed out" in raw:
        reason = "browser operation timed out"
    elif "singletonlock" in raw or "processsingleton" in raw or "profile is in use" in raw:
        reason = "the browser profile is already in use"
    elif "permission denied" in raw or "access denied" in raw:
        reason = "browser access was denied"
    else:
        reason = type(error).__name__
    safe_error = PlaywrightError(reason)
    _LOG.warning(
        "browser_tool_failed",
        extra={"tool": tool, "error": reason},
        exc_info=(PlaywrightError, safe_error, error.__traceback__),
    )
    return reason


def closed_page_result() -> BrowserClosedError:
    """No live page: the closed result with its hint (task 327 round 8).

    The upload recheck's ``current_url`` read this as a plain
    page-changed, so a browser that closed while the gate waited
    told the model nothing about navigating again. Still a
    ``BrowserDriverError``, for callers that treat "not started
    yet" as a state.
    """
    return BrowserClosedError(
        "The browser page is closed or has not started. "
        "Call browser_navigate again; it opens a fresh page"
    )


def closed_hint(reason: str) -> str:
    """A closed browser is recoverable by navigating again, which opens a fresh page."""
    if reason != _CLOSED_REASON:
        return ""
    return " Call browser_navigate again; it opens a fresh page."
