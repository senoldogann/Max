"""Engine test hooks."""

from support.api_compat_baseline import header_line


def pytest_report_header() -> str:
    """Name the contract gate baseline at the top of every run
    (task 365, round-4 finding 1): pytest prints the header
    without -q, green or red, where a passing gate test's print
    output never reached the CI log."""
    return header_line()
