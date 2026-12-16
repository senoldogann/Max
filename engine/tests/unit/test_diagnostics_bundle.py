"""Task 658: the archive is bounded, deterministic and free of private fields."""

import base64
import io
import json
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote
from uuid import UUID
from zipfile import ZipFile

import pytest

from maxd.diagnostics.bundle import BundleIdentity, build_bundle
from maxd.diagnostics.sink import SINK_FILE_NAME
from maxd.diagnostics.sources import SourceTooLarge, open_sources
from maxd.json_types import JsonObject
from maxd.problem_reports import ReportBody

NOW = datetime(2026, 12, 15, 5, tzinfo=UTC)
AT = "2026-12-15T04:55:00Z"
REQUEST = UUID("a6542dd1-2db1-4534-8e02-4ee9a832147f")
RUN = "9d678597abfb4dfb90113a0c11af3d9b"
UNRELATED_RUN = "9d678597abfb4dfb90113a0c11af3d9a"
PRIVATE = "/Users/synthetic-owner/secret.txt"
URL = "https://synthetic-user:secret@example.invalid/synthetic"
IDENTITY = BundleIdentity("0.1.0", "a" * 64, URL, 3, 63, 62, 5, 2, True, "1.0", "26.1")
PLAIN = {"manifest.json", "engine-lines.jsonl", "errors.json"}


def _archive(logs: Path, report: ReportBody | None = None) -> bytes:
    with open_sources(logs) as files:
        return build_bundle(files, NOW, IDENTITY, report, frozenset(), frozenset())


def _members(data: bytes) -> dict[str, bytes]:
    with ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        assert all(info.date_time == (1980, 1, 1, 0, 0, 0) for info in archive.infolist())
        return {name: archive.read(name) for name in archive.namelist()}


def _run_end(at: str, run_id: str) -> JsonObject:
    return {
        "at": at,
        "kind": "run_finalized",
        "run_id": run_id,
        "status": "failed",
        "duration_ms": 4.0,
        "code": "transient",
        "payload": PRIVATE,
    }


def _sources(logs: Path) -> None:
    rows: list[JsonObject] = [
        _run_end("2026-12-15T03:59:00Z", UNRELATED_RUN),
        _run_end("2026-12-15T04:00:00Z", UNRELATED_RUN),
        {
            "at": "2026-12-15T04:54:59.899Z",
            "kind": "run_admitted",
            "run_id": RUN,
            "request_id": str(REQUEST),
            "outcome": "created",
        },
        _run_end(AT, RUN),
        _run_end(AT, UNRELATED_RUN),
        _run_end("2026-12-15T05:00:00Z", UNRELATED_RUN),
        _run_end("2026-12-15T05:00:01Z", RUN),
    ]
    # Future admissions must not link an existing unrelated run into a named export.
    rows.append(rows[2] | {"at": "2026-12-15T05:00:01Z", "run_id": UNRELATED_RUN})
    text = "".join(json.dumps(row) + "\n" for row in rows)
    # A complete row with duplicate keys and a crash-torn final row are both invalid.
    duplicate = json.dumps(_run_end(AT, RUN)).replace('"at":', '"at":"2000-01-01T00:00:00Z","at":')
    (logs / SINK_FILE_NAME).write_text(text + duplicate + '\n{"torn":"' + PRIVATE)
    (logs / "engine-install.log").write_text(PRIVATE + "\n" + URL)
    (logs / "maxd.log").write_text(PRIVATE + "\n" + URL)


def _report(request_id: UUID | None) -> ReportBody:
    return ReportBody.model_validate(
        {
            "id": UUID("9831f4a8-9326-4fdb-ba43-f91d3941b421"),
            "created_at": NOW,
            "note": PRIVATE,
            "platform": "ios",
            "app_version": "1.0",
            "app_build": "31",
            "os_version": URL,
            "device_model": PRIVATE,
            "api_version": 3,
            "connection": "live",
            "screen": "settings",
            "events": [
                {
                    "at": AT,
                    "kind": "http",
                    "method": "POST",
                    "route": URL,
                    "status": 500,
                    "ms": 4.0,
                    "error_code": PRIVATE,
                    "request_id": request_id,
                }
            ],
            "previous_session_events": [],
            "screenshot_jpeg": base64.b64encode(URL.encode()).decode(),
        }
    )


def test_named_report_carries_only_correlated_rows_and_projected_metadata(tmp_path: Path) -> None:
    _sources(tmp_path)
    archive = _members(_archive(tmp_path, _report(REQUEST)))
    assert set(archive) == PLAIN | {"report.json"}
    for content in archive.values():
        for canary in (URL, PRIVATE):
            assert canary.encode() not in content
            assert base64.b64encode(canary.encode()) not in content
            assert quote(canary, safe="").encode() not in content
    lines = archive["engine-lines.jsonl"].splitlines()
    assert len(lines) == 2 and all(RUN.encode() in line for line in lines)
    assert archive["errors.json"].count(b'"transient"') == 1
    assert b'"invalid_lines":2' in archive["manifest.json"]
    assert b'"from":"2026-12-15T04:54:59.899000+00:00"' in archive["manifest.json"]


def test_named_report_without_a_request_never_falls_back_to_all_rows(tmp_path: Path) -> None:
    _sources(tmp_path)
    archive = _members(_archive(tmp_path, _report(None)))
    assert set(archive) == PLAIN | {"report.json"}
    assert archive["engine-lines.jsonl"] == b""
    assert archive["errors.json"] == b"[]"


def test_plain_bundle_is_repeatable_and_keeps_only_the_closed_hour_window(tmp_path: Path) -> None:
    _sources(tmp_path)
    data = _archive(tmp_path)
    assert data == _archive(tmp_path)
    archive = _members(data)
    assert set(archive) == PLAIN
    lines = archive["engine-lines.jsonl"]
    assert len(lines.splitlines()) == 5
    assert b"04:00:00" in lines and b"05:00:00" in lines
    assert b"03:59:00" not in lines and b"05:00:01" not in lines
    assert b"03:59:00" in archive["manifest.json"]


def test_zip_overhead_alone_counts_against_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.diagnostics.bundle.MAX_BUNDLE_BYTES", 128)
    with pytest.raises(SourceTooLarge, match="bundle"):
        _archive(tmp_path)


def test_errors_are_limited_to_the_last_fifty_selected(tmp_path: Path) -> None:
    rows = [_run_end(f"2026-12-15T04:55:{index:02}Z", RUN) for index in range(55)]
    (tmp_path / SINK_FILE_NAME).write_text("".join(json.dumps(row) + "\n" for row in rows))
    errors = _members(_archive(tmp_path))["errors.json"]
    assert errors.count(b'"transient"') == 50
    assert b"04:55:04" not in errors
    assert b"04:55:05" in errors and b"04:55:54" in errors
