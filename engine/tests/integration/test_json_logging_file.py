"""Logging writes redacted JSON lines to the rotated log file."""

import io
import json
import logging
import stat
import sys
from pathlib import Path
from typing import TextIO, cast

import pytest

from maxd.json_logging import configure_logging
from support.logging_state import restore_logging_state, snapshot_logging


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


def test_a_restore_after_a_logging_leak_keeps_the_next_record_quiet(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression for task 825, in one test so xdist cannot reorder it.

    Found when ``test_request_logs_are_selective_and_safe_on_both_listeners``
    flaked: a ``main()`` test under ``capsys`` left ``configure_logging``'s
    root ``StreamHandler`` on a capture stream pytest then closed, and the
    next test's first record printed ``--- Logging error ---`` to stderr.
    Here the leaked stream is closed by hand. Without the restore the probe
    record hits the closed stream; after ``restore_logging_state`` it does not.
    """
    saved = snapshot_logging()
    leaked = io.StringIO()
    monkeypatch.setattr(sys, "stdout", leaked)
    configure_logging(logging.INFO, tmp_path)
    leaked.close()
    logging.getLogger("maxd.test").warning("probe before restore")
    assert "Logging error" in capsys.readouterr().err

    restore_logging_state(saved)
    logging.getLogger("maxd.test").warning("probe after restore")
    assert "Logging error" not in capsys.readouterr().err
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler):
            assert not cast("TextIO", handler.stream).closed
