"""Logging writes redacted JSON lines to the rotated log file."""

import json
import logging
import stat
from pathlib import Path
from typing import TextIO, cast

import pytest

from maxd.json_logging import configure_logging


def test_logging_writes_redacted_json_to_file(tmp_path: Path) -> None:
    root = logging.getLogger()
    previous_handlers = root.handlers[:]
    previous_level = root.level
    try:
        configure_logging(logging.INFO, tmp_path)
        logging.getLogger("maxd.test").info("probe", extra={"api_key": "shh", "run_id": "r1"})
        for handler in root.handlers:
            handler.flush()
        log_file = tmp_path / "maxd.log"
        assert stat.S_IMODE(tmp_path.stat().st_mode) == 0o700
        assert stat.S_IMODE(log_file.stat().st_mode) == 0o600
        lines = log_file.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1
        payload = cast(dict[str, object], json.loads(lines[0]))
        assert payload["api_key"] == "[redacted]"
        assert payload["run_id"] == "r1"
    finally:
        for handler in root.handlers:
            if isinstance(handler, logging.FileHandler):
                handler.close()
        root.handlers = previous_handlers
        root.setLevel(previous_level)


def test_routine_mcp_sdk_lines_stay_out_but_its_warnings_do_not(tmp_path: Path) -> None:
    root = logging.getLogger()
    mcp = logging.getLogger("mcp")
    previous_handlers = root.handlers[:]
    previous_level = root.level
    previous_mcp_level = mcp.level
    try:
        configure_logging(logging.INFO, tmp_path)
        sdk = logging.getLogger("mcp.server.streamable_http")
        sdk.info("Terminating session: None")
        sdk.warning("session store unavailable")
        logging.getLogger("maxd.test").info("probe")
        for handler in root.handlers:
            handler.flush()
        lines = (tmp_path / "maxd.log").read_text(encoding="utf-8").splitlines()
        messages = [cast(dict[str, object], json.loads(line))["message"] for line in lines]
        assert messages == ["session store unavailable", "probe"]
    finally:
        for handler in root.handlers:
            if isinstance(handler, logging.FileHandler):
                handler.close()
        root.handlers = previous_handlers
        root.setLevel(previous_level)
        mcp.setLevel(previous_mcp_level)


def test_a_logging_leak_does_not_reach_the_next_test_first(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """First half of the task-825 regression pair: leak on purpose.

    ``configure_logging`` points a root ``StreamHandler`` at the current
    ``sys.stdout``. Under ``capsys`` that is a capture stream pytest
    closes when the test ends; without the conftest restore, the handler
    stays on root and the next test's first record fails on the closed
    stream. This test deliberately does not clean up after itself, the
    way the ``main()`` tests cannot.
    """
    configure_logging(logging.INFO, tmp_path)
    logging.getLogger("maxd.test").info("probe")


def test_a_logging_leak_does_not_reach_the_next_test_second(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Second half: logging after a leaked handler stays silent.

    Runs after the test above in definition order. Before the conftest
    restore, the leaked handler made this record print a
    ``--- Logging error ---`` traceback to stderr.
    """
    logging.getLogger("maxd.test").info("probe")
    assert capsys.readouterr().err == ""
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler):
            assert not cast("TextIO", handler.stream).closed
