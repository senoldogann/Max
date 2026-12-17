"""Task 838: daily rollup of 5xx responses and engine restarts, counts only."""

import json
import logging
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd import main as main_module
from maxd.diagnostics import request_rollup as rollup_module
from maxd.diagnostics.lines import RequestAnswered
from maxd.diagnostics.request_rollup import DAILY_ROLLUP_FILE_NAME, RequestRollup
from maxd.diagnostics.sink import DiagnosticsSink

_ID = "4e1c1d1c-0000-4000-8000-000000000001"


def _request(status: int) -> RequestAnswered:
    return RequestAnswered(_ID, "GET", "/v1/health", status, 10.0, None)


def test_daily_rollup_counts_only_5xx_responses(tmp_path: Path) -> None:
    now = [datetime(2026, 12, 12, 14, 30, tzinfo=UTC)]
    sink = DiagnosticsSink(tmp_path, lambda: now[0])
    for status in (200, 404, 500, 503):
        sink.write(_request(status))
    sink.request_rollup.close()
    rows = sink.request_rollup.daily_buckets()
    assert [(row.day, row.responses_5xx, row.restarts) for row in rows] == [("2026-12-12", 2, 0)]
    path = tmp_path / DAILY_ROLLUP_FILE_NAME
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert [json.loads(line) for line in path.read_text().splitlines()] == [
        {"day": "2026-12-12", "responses_5xx": 2, "restarts": 0}
    ]


def test_daily_rollup_splits_utc_days_and_keeps_restarts(tmp_path: Path) -> None:
    now = [datetime(2026, 12, 12, 23, 59, tzinfo=UTC)]
    sink = DiagnosticsSink(tmp_path, lambda: now[0])
    sink.write(_request(500))
    sink.record_restart()
    now[0] += timedelta(minutes=1)
    sink.write(_request(200))
    sink.write(_request(502))
    sink.record_restart()
    sink.record_restart()
    sink.request_rollup.close()
    rows = RequestRollup(tmp_path, lambda: now[0]).daily_buckets()
    assert [(row.day, row.responses_5xx, row.restarts) for row in rows] == [
        ("2026-12-12", 1, 1),
        ("2026-12-13", 1, 2),
    ]


def test_daily_rollup_prunes_old_days_and_skips_bad_rows(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / DAILY_ROLLUP_FILE_NAME
    path.write_text(
        "not-json\n"
        + json.dumps({"day": "2026-11-01", "responses_5xx": 4, "restarts": 1})
        + "\n"
        + json.dumps({"day": "2026-12-16", "responses_5xx": 2, "restarts": 1})
        + "\n"
    )
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    with caplog.at_level(logging.WARNING):
        sink = DiagnosticsSink(tmp_path, lambda: now)
        sink.record_restart()
        sink.request_rollup.close()
        rows = sink.request_rollup.daily_buckets()
    assert [(row.day, row.responses_5xx, row.restarts) for row in rows] == [("2026-12-16", 2, 2)]
    assert caplog.messages.count("diagnostics_request_rollup_failed") == 1
    assert [json.loads(line) for line in path.read_text().splitlines()] == [
        {"day": "2026-12-16", "responses_5xx": 2, "restarts": 2}
    ]


def test_main_counts_a_restart_even_when_start_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MAX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(main_module, "utc_now", lambda: datetime(2026, 12, 16, 23, 59, tzinfo=UTC))

    def fail(_settings: object) -> None:
        raise SystemExit(1)

    monkeypatch.setattr(main_module, "_start", fail)
    with pytest.raises(SystemExit):
        main_module.main()
    path = tmp_path / "logs" / DAILY_ROLLUP_FILE_NAME
    assert [json.loads(line) for line in path.read_text().splitlines()] == [
        {"day": "2026-12-16", "responses_5xx": 0, "restarts": 1}
    ]


def test_daily_write_failure_never_compacts_minute_and_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 957 (dot post-land review): a daily failure set the minute compact flag."""
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    rollup = RequestRollup(tmp_path, lambda: now)
    real_replace = os.replace
    failed_daily: list[object] = []

    def fail_daily(source: object, destination: object) -> None:
        if Path(str(destination)).name == DAILY_ROLLUP_FILE_NAME:
            failed_daily.append(destination)
            raise OSError("daily disk full")
        real_replace(source, destination)  # type: ignore[arg-type]

    monkeypatch.setattr(os, "replace", fail_daily)
    rollup._record(_request(500), now)  # pyright: ignore[reportPrivateUsage]
    rollup._flush_daily()  # pyright: ignore[reportPrivateUsage]
    minute_path = tmp_path / rollup_module.REQUEST_ROLLUP_FILE_NAME
    assert len(minute_path.read_text().splitlines()) == 1
    assert not (tmp_path / DAILY_ROLLUP_FILE_NAME).exists()
    rollup._record(_request(503), now)  # pyright: ignore[reportPrivateUsage]
    assert len(minute_path.read_text().splitlines()) == 2  # append, no minute rewrite
    monkeypatch.setattr(os, "replace", real_replace)
    rollup._flush_daily()  # pyright: ignore[reportPrivateUsage]  # one coalesced rewrite retries both queued counts
    assert [(row.day, row.responses_5xx) for row in rollup.daily_buckets()] == [("2026-12-16", 2)]
    assert len(failed_daily) == 1
    assert rollup.failures == 1


def test_minute_bucket_limit_still_counts_daily_5xx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Task 957: the minute limit early return skipped the daily count."""
    monkeypatch.setattr(rollup_module, "_MAX_BUCKETS", 0)
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    sink = DiagnosticsSink(tmp_path, lambda: now)
    sink.write(_request(500))
    sink.request_rollup.close()
    assert sink.request_rollup.buckets() == ()
    rows = sink.request_rollup.daily_buckets()
    assert [(row.day, row.responses_5xx) for row in rows] == [("2026-12-16", 1)]


def test_daily_retention_is_exactly_30_utc_days_inclusive(tmp_path: Path) -> None:
    """Task 957: the old cutoff kept up to 31 calendar rows."""
    rows = [
        {"day": day, "responses_5xx": 1, "restarts": 0}
        for day in ("2026-11-16", "2026-11-17", "2026-12-16")
    ]
    path = tmp_path / DAILY_ROLLUP_FILE_NAME
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    kept = RequestRollup(tmp_path, lambda: now).daily_buckets()
    assert [row.day for row in kept] == ["2026-11-17", "2026-12-16"]
    assert [json.loads(line)["day"] for line in path.read_text().splitlines()] == [
        "2026-11-17",
        "2026-12-16",
    ]


def test_two_writers_sharing_a_log_dir_keep_both_increments(tmp_path: Path) -> None:
    """Task 957: load-once plus atomic rename lost the other writer's increment."""
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    first, second = RequestRollup(tmp_path, lambda: now), RequestRollup(tmp_path, lambda: now)
    first.daily_buckets()
    second.daily_buckets()
    first.record_restart(now)
    first.close()
    second.record_restart(now)
    second.close()
    assert RequestRollup(tmp_path, lambda: now).daily_buckets()[0].restarts == 2
