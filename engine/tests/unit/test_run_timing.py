"""Unit tests: the run timing table script (task 690)."""

import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import ModuleType

import pytest

from maxd.agent.tools.step_timing import StepTiming
from maxd.tool_steps import ToolStepEvent, tool_step_to_dict

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _database(path: Path) -> None:
    step = ToolStepEvent(
        call_id="call-1",
        kind="app_act",
        tool="desktop_act",
        target="com.apple.TextEdit",
        outcome="ok",
        reason=None,
        started_at="2026-12-15T00:00:00+00:00",
        duration_ms=40,
        timings=(
            StepTiming(0, gate_ms=3, dispatch_ms=20, settle_ms=11, model_gap_ms=900, ttft_ms=700),
            StepTiming(1, gate_ms=1, dispatch_ms=5, settle_ms=0),
        ),
    )
    with sqlite3.connect(path) as connection:
        connection.execute(
            "CREATE TABLE run_events (id INTEGER PRIMARY KEY, run_id TEXT, type TEXT, data TEXT)"
        )
        connection.execute(
            "INSERT INTO run_events (run_id, type, data) VALUES (?, 'tool_step', ?)",
            ("run-1", json.dumps(tool_step_to_dict(step))),
        )


def test_the_timing_table_prints_one_row_per_desktop_step(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    script = _script("run_timing")
    database = tmp_path / "maxd.sqlite3"
    _database(database)
    assert script.main([str(database), "run-1"]) == 0
    output = capsys.readouterr().out
    lines = output.splitlines()
    assert lines[0].split(chr(9)) == [
        "step",
        "call_id",
        "model_gap_ms",
        "gate_ms",
        "dispatch_ms",
        "settle_ms",
        "ttft_ms",
    ]
    assert lines[1].split(chr(9)) == ["0", "call-1", "900", "3", "20", "11", "700"]
    assert lines[2].split(chr(9)) == ["1", "call-1", "-", "1", "5", "0", "-"]
    # Only ids, step indices and milliseconds: no target, action or result words.
    assert "TextEdit" not in output
    assert "desktop_act" not in output
