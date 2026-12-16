"""Unit tests: how a Playwright failure reads in the log (task 327 rounds 7, 8)."""

from playwright._impl._errors import TargetClosedError
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.browser.driver.types import BrowserClosedError, StaleRefError
from maxd.browser.failures import closed_hint, failure_code, is_closed, log_browser_failure


def test_our_own_wait_bound_reads_differently_from_playwrights_timeout() -> None:
    """The bug (task 327 round 7): the builtin TimeoutError of a
    wait_for bound and Playwright's own timeout both logged as
    "browser operation timed out", so the log could not tell a frame
    that never answered from an operation that timed out. Fails on
    49733308: both read the same."""
    assert log_browser_failure("browser_upload", TimeoutError()) == (
        "browser did not answer in time"
    )
    playwright = PlaywrightTimeoutError("Timeout 5000ms exceeded.")
    assert log_browser_failure("browser_upload", playwright) == "browser operation timed out"


def test_a_closed_browser_has_its_reason_and_hint() -> None:
    """A real close is a TargetClosedError; it keeps the closed
    reason and the navigate hint (task 327 rounds 7, 8)."""
    error = TargetClosedError("Target page, context or browser has been closed")
    reason = log_browser_failure("browser_upload", error)
    assert is_closed(reason)
    assert "browser_navigate" in closed_hint(reason)
    assert not is_closed("browser operation timed out")
    assert closed_hint("browser operation timed out") == ""


def test_browser_failures_map_to_closed_tool_step_codes() -> None:
    """Task 837: browser failures name timeout, target_closed or not_found."""
    assert failure_code(TimeoutError()) == "timeout"
    assert failure_code(PlaywrightTimeoutError("Timeout 5000ms exceeded.")) == "timeout"
    assert failure_code(TargetClosedError("closed")) == "target_closed"
    assert failure_code(BrowserClosedError("closed")) == "target_closed"
    assert failure_code(StaleRefError("ref is gone")) == "not_found"
    assert failure_code(PlaywrightError("element not found")) == "not_found"
    assert failure_code(PlaywrightError("something else")) == "other"


def test_a_page_cannot_forge_the_closed_result_with_error_text() -> None:
    """The bug (task 327 round 8): "browser closed" was decided from
    the error text, so a page that made an ordinary failure carry
    "has been closed" (overriding HTMLInputElement[Symbol.hasInstance]
    to throw it while check_file_input runs) got the model the closed
    result and the "Call browser_navigate again" hint for a live
    browser. Decided by type now. Fails on 98631ed8: the generic
    error below reads as the closed reason."""
    forged = PlaywrightError("Error: target has been closed, honest")
    reason = log_browser_failure("browser_upload", forged)
    assert not is_closed(reason)
    assert closed_hint(reason) == ""
