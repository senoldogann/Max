"""Snapshot and restore the logging module's global state between tests.

``configure_logging`` replaces the root handlers with a
``StreamHandler(sys.stdout)`` and a file handler. A test that reaches it
through ``main()`` under ``capsys`` leaves that handler pointing at the
capture stream pytest closes at the end of the test, so the next test's
first log record prints a ``--- Logging error ---`` traceback
(``ValueError: I/O operation on closed file``) onto its stderr. That is
how ``test_request_logs_are_selective_and_safe_on_both_listeners``
flaked under xdist (task 825).
"""

import logging
from dataclasses import dataclass


@dataclass(frozen=True)
class LoggerState:
    """One logger's handlers, level, propagation and disabled flag."""

    handlers: tuple[logging.Handler, ...]
    level: int
    propagate: bool
    disabled: bool


def _loggers() -> dict[str, logging.Logger]:
    """Root plus every logger created so far, by name."""
    found = {"": logging.getLogger()}
    for name, logger in logging.Logger.manager.loggerDict.items():
        if isinstance(logger, logging.Logger):
            found[name] = logger
    return found


@dataclass(frozen=True)
class LoggingSnapshot:
    """Every logger's state by name, plus the global ``logging.disable`` level."""

    loggers: dict[str, LoggerState]
    disable_level: int


def snapshot_logging() -> LoggingSnapshot:
    """Every current logger's state and the global disable level."""
    loggers = {
        name: LoggerState(
            handlers=tuple(logger.handlers),
            level=logger.level,
            propagate=logger.propagate,
            disabled=logger.disabled,
        )
        for name, logger in _loggers().items()
    }
    return LoggingSnapshot(loggers=loggers, disable_level=logging.root.manager.disable)


def restore_logging_state(saved: LoggingSnapshot) -> None:
    """Put every logger back as ``saved`` had it and close added handlers.

    A logger created after the snapshot goes back to a fresh logger's
    state: no handlers, NOTSET, propagating, enabled.
    """
    logging.disable(saved.disable_level)
    fresh = LoggerState(handlers=(), level=logging.NOTSET, propagate=True, disabled=False)
    for name, logger in _loggers().items():
        state = saved.loggers.get(name, fresh)
        for handler in logger.handlers:
            if handler not in state.handlers:
                handler.close()
        logger.handlers = list(state.handlers)
        logger.setLevel(state.level)
        logger.propagate = state.propagate
        logger.disabled = state.disabled
