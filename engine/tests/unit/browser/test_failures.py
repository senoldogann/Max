"""Unit tests: how a Playwright failure reads in the log (task 327 round 7)."""

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.browser.failures import closed_hint, log_browser_failure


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
    from maxd.browser.failures import is_closed

    error = PlaywrightError("Target page, context or browser has been closed")
    reason = log_browser_failure("browser_upload", error)
    assert is_closed(reason)
    assert "browser_navigate" in closed_hint(reason)
    assert not is_closed("browser operation timed out")
    assert closed_hint("browser operation timed out") == ""
