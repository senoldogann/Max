"""Engine test hooks."""

import logging
from collections.abc import Generator

import pytest

from support.api_compat_baseline import header_line


def pytest_report_header() -> str:
    """Name the contract gate baseline at the top of every run
    (task 365, round-4 finding 1): pytest prints the header
    without -q, green or red, where a passing gate test's print
    output never reached the CI log."""
    return header_line()


def _loggers() -> dict[str, logging.Logger]:
    """Root plus every logger created so far, by name."""
    found = {"": logging.getLogger()}
    for name, logger in logging.Logger.manager.loggerDict.items():
        if isinstance(logger, logging.Logger):
            found[name] = logger
    return found


@pytest.fixture(autouse=True)
def restore_logging() -> Generator[None]:
    """Undo a test's logging changes before the next test in this worker.

    ``configure_logging`` replaces the root handlers with a
    ``StreamHandler(sys.stdout)`` and a file handler. A test that reaches
    it through ``main()`` under ``capsys`` leaves that handler pointing at
    the capture stream pytest closes at the end of the test, so the next
    test's first log record prints a ``--- Logging error ---`` traceback
    (``ValueError: I/O operation on closed file``) onto its stderr. That
    is how ``test_request_logs_are_selective_and_safe_on_both_listeners``
    flaked under xdist (task 825): it asserts stderr is empty, and its
    setup logs before it installs its own handlers.

    Snapshot every logger's handlers, level, propagation and disabled
    flag, then restore them and close handlers the test added, so no
    test can leak logging state into the next one.
    """
    before = {
        name: (logger.handlers[:], logger.level, logger.propagate, logger.disabled)
        for name, logger in _loggers().items()
    }
    yield
    for name, logger in _loggers().items():
        saved = before.get(name)
        if saved is None:
            handlers, level, propagate, disabled = [], logging.NOTSET, True, False
        else:
            handlers, level, propagate, disabled = saved
        for handler in logger.handlers:
            if handler not in handlers:
                handler.close()
        logger.handlers = handlers
        logger.setLevel(level)
        logger.propagate = propagate
        logger.disabled = disabled
