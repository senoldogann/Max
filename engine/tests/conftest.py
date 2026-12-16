"""Engine test hooks."""

from collections.abc import Generator

import pytest

from support.api_compat_baseline import header_line
from support.logging_state import restore_logging_state, snapshot_logging


def pytest_report_header() -> str:
    """Name the contract gate baseline at the top of every run
    (task 365, round-4 finding 1): pytest prints the header
    without -q, green or red, where a passing gate test's print
    output never reached the CI log."""
    return header_line()


@pytest.fixture(autouse=True)
def restore_logging() -> Generator[None]:
    """Undo a test's logging changes before the next test in this worker.

    See ``support.logging_state`` for the leak this stops (task 825).
    """
    saved = snapshot_logging()
    yield
    restore_logging_state(saved)
