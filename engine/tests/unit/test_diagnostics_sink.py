"""The diagnostics sink: its lines, its file, its rotation and its failures (task 366)."""

import json
import logging
import os
import stat
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

from maxd.diagnostics import sink as sink_module
from maxd.diagnostics.lines import (
    LINES,
    DiagnosticsLine,
    FinalStatus,
    GateDecision,
    ProviderCall,
    RequestAnswered,
    RunAdmitted,
    RunFinalized,
    ToolStep,
)
from maxd.diagnostics.request_rollup import REQUEST_ROLLUP_FILE_NAME, RequestRollup
from maxd.diagnostics.run_lines import provider_call, run_finalized
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink, line_kind
from maxd.providers.base import Error, ErrorCode

_NOW = datetime(2026, 12, 12, 14, 30, tzinfo=UTC)


def _clock() -> datetime:
    return _NOW


def _sink(directory: Path) -> DiagnosticsSink:
    return DiagnosticsSink(directory, _clock)


def _lines(directory: Path) -> list[dict[str, object]]:
    text = (directory / SINK_FILE_NAME).read_text()
    return [json.loads(line) for line in text.splitlines()]


def _each_kind() -> list[DiagnosticsLine]:
    """One line of every kind, with the values only that kind may carry."""
    return [
        RunAdmitted("4e1c1d1c-0000-4000-8000-000000000001", "run-1", "queued"),
        RequestAnswered(
            "4e1c1d1c-0000-4000-8000-000000000002",
            "POST",
            "/v1/conversations/{conversation_id}/messages",
            201,
            12.5,
            None,
        ),
        ProviderCall("run-1", "claude_cli", "custom", 900.0, 0, None, 10, 20),
        ToolStep("run-1", "web_fetch", "ok", 30.0, None),
        GateDecision(
            "run-1",
            "4e1c1d1c-0000-4000-8000-000000000003",
            "browser_open",
            "asked",
            "web_browsing",
            "allowed",
            None,
        ),
        RunFinalized("run-1", "timed_out", 600.0, "timed_out"),
    ]


def test_provider_call_keeps_prompt_sizes_and_version() -> None:
    """Task 837: a provider line ties prompt and history sizes to prompt_version."""
    line = provider_call(
        "claude-subscription",
        "run-1",
        12.5,
        None,
        700,
        prompt_chars=1234,
        history_chars=567,
        prompt_version=42,
    )
    assert (line.prompt_chars, line.history_chars, line.prompt_version) == (1234, 567, 42)


def test_provider_call_keeps_usage_fields_separate() -> None:
    """Task 837: cache reads, cache writes, fresh input and turns stay apart."""
    line = provider_call(
        "claude-subscription",
        "run-1",
        12.5,
        None,
        700,
        tokens_in=2,
        tokens_out=8,
        cache_read=10,
        cache_creation=930,
        num_turns=3,
    )
    assert (
        line.tokens_in,
        line.tokens_out,
        line.cache_read,
        line.cache_creation,
        line.num_turns,
    ) == (2, 8, 10, 930, 3)


def test_tool_step_and_provider_call_carry_model_gap_and_ttft() -> None:
    """Task 837: both lines keep the model gap and first-token clocks."""
    step = ToolStep("run-1", "web_fetch", "ok", 30.0, None, model_gap_ms=900, ttft_ms=700)
    call = provider_call("claude-subscription", "run-1", 12.5, None, 700, model_gap_ms=900)
    assert (step.model_gap_ms, step.ttft_ms) == (900, 700)
    assert (call.model_gap_ms, call.ttft_ms) == (900, 700)


def test_request_answered_rolls_up_per_minute_and_keeps_30_days(tmp_path: Path) -> None:
    """Task 837: request lines roll up per minute and old buckets expire after 30 days."""
    now = [datetime(2026, 12, 12, 14, 30, tzinfo=UTC)]
    sink = DiagnosticsSink(tmp_path, lambda: now[0])
    request = RequestAnswered(
        "4e1c1d1c-0000-4000-8000-000000000002", "GET", "/v1/health", 200, 10.0, None
    )
    sink.write(request)
    sink.write(
        RequestAnswered(
            "4e1c1d1c-0000-4000-8000-000000000002", "GET", "/v1/health", 200, 20.0, None
        )
    )
    sink.write(
        RequestAnswered(
            "4e1c1d1c-0000-4000-8000-000000000002", "GET", "/v1/health", 500, 30.0, None
        )
    )
    sink.request_rollup.close()
    buckets = sink.request_rollup.buckets()
    assert [
        (b.minute, b.status, b.count, b.duration_ms_sum, b.duration_ms_max) for b in buckets
    ] == [
        ("2026-12-12T14:30", 200, 2, 30.0, 20.0),
        ("2026-12-12T14:30", 500, 1, 30.0, 30.0),
    ]
    assert stat.S_IMODE(os.stat(tmp_path / REQUEST_ROLLUP_FILE_NAME).st_mode) == 0o600
    now[0] += timedelta(minutes=1)
    sink = DiagnosticsSink(tmp_path, lambda: now[0])
    sink.write(request)
    sink.request_rollup.close()
    assert len(RequestRollup(tmp_path, lambda: now[0]).buckets()) == 3
    now[0] += timedelta(days=31)
    assert not RequestRollup(tmp_path, lambda: now[0]).buckets()
    assert not sink.request_rollup.buckets()
    sink = DiagnosticsSink(tmp_path, lambda: now[0])
    sink.write(request)
    sink.request_rollup.close()
    assert [b.minute for b in sink.request_rollup.buckets()] == ["2027-01-12T14:31"]


def test_every_line_kind_is_written_and_reads_back(tmp_path: Path) -> None:
    sink = _sink(tmp_path)
    written = _each_kind()
    for line in written:
        sink.write(line)
    read = _lines(tmp_path)
    assert len(read) == len(written)
    assert [item["kind"] for item in read] == [line_kind(line) for line in written]
    assert read[0]["at"] == _NOW.isoformat()
    assert read[0]["run_id"] == "run-1"
    assert read[3]["tool"] == "web_fetch"
    assert read[5]["status"] == "timed_out"


def test_a_line_kind_is_its_snake_case_class_name() -> None:
    assert line_kind(RunAdmitted("a", "b", "created")) == "run_admitted"
    assert line_kind(RequestAnswered("a", "GET", "/v1/health", 200, 1.0, None)) == (
        "request_answered"
    )


def test_the_file_is_0600_and_its_folder_0700(tmp_path: Path) -> None:
    directory = tmp_path / "logs"
    _sink(directory).write(RunAdmitted("a", "b", "created"))
    assert stat.S_IMODE(os.stat(directory).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(directory / SINK_FILE_NAME).st_mode) == 0o600


def test_the_sink_rotates_and_keeps_three_older_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sink_module, "MAX_BYTES", 300)
    sink = _sink(tmp_path)
    for number in range(20):
        sink.write(RunAdmitted(f"request-{number}", "run-1", "created"))
    names = sorted(path.name for path in tmp_path.iterdir())
    assert names == [
        SINK_FILE_NAME,
        f"{SINK_FILE_NAME}.1",
        f"{SINK_FILE_NAME}.2",
        f"{SINK_FILE_NAME}.3",
    ]
    # Every file the rotation made is 0600 too, not only the first.
    for name in names:
        assert stat.S_IMODE(os.stat(tmp_path / name).st_mode) == 0o600
    assert "request-19" in (tmp_path / SINK_FILE_NAME).read_text()


def test_a_failed_write_is_counted_and_never_raises(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A full or broken folder is a counted failure, not a failed run (change 9)."""
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("")
    sink = _sink(blocked)
    with caplog.at_level(logging.WARNING):
        sink.write(RunAdmitted("a", "b", "created"))
        sink.write(RunAdmitted("c", "d", "created"))
    assert sink.failures == 2
    failures = [
        record for record in caplog.records if record.getMessage() == "diagnostics_sink_failed"
    ]
    assert len(failures) == 1
    assert isinstance(vars(failures[0])["errno"], int)


def test_a_recovered_write_logs_its_state_change_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocked = tmp_path / "not-a-folder"
    blocked.write_text("")
    sink = _sink(blocked)
    sink.write(RunAdmitted("a", "b", "created"))
    blocked.unlink()
    with caplog.at_level(logging.INFO):
        sink.write(RunAdmitted("c", "d", "created"))
        sink.write(RunAdmitted("e", "f", "created"))
    recovered = [
        record for record in caplog.records if record.getMessage() == "diagnostics_sink_recovered"
    ]
    assert len(recovered) == 1


def test_every_error_code_has_a_final_status() -> None:
    """A new ``ErrorCode`` is a type error in run_lines, and every one maps here."""
    statuses = set(get_args(FinalStatus.__value__))
    for code in get_args(ErrorCode):
        assert run_finalized("run-1", Error(code, "ended"), 1.0).status in statuses
    assert run_finalized("run-1", Error("timed_out", "ended"), 1.0).status == "timed_out"
    assert run_finalized("run-1", Error("interrupted", "ended"), 1.0).status == "cancelled"


def test_no_line_field_is_plain_str() -> None:
    """Every field is typed, so a free-text value cannot reach the sink (change 9)."""
    for kind in LINES:
        for field in fields(kind):
            hinted = get_type_hints(kind)[field.name]
            assert hinted is not str, f"{kind.__name__}.{field.name} is plain str"


@dataclass(frozen=True, slots=True)
class _PageText:
    """An engine dataclass that carries owner words: a dataclass, but no sink kind."""

    summary: str


def test_a_dataclass_that_is_not_a_sink_kind_is_refused(tmp_path: Path) -> None:
    """A dataclass check is not enough: only the sink's own kinds may be written."""
    sink = _sink(tmp_path)
    with pytest.raises(TypeError):
        sink.write(_PageText("owner words"))  # pyright: ignore[reportArgumentType] the wrong kind on purpose: the sink must refuse it at run time
    assert not (tmp_path / SINK_FILE_NAME).exists()
