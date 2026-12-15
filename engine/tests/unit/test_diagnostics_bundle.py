"""Task 658: the shareable ZIP must preserve correlation, not private source text."""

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
from maxd.problem_reports import ReportBody

NOW = datetime(2026, 12, 15, 5, tzinfo=UTC)
AT = "2026-12-15T04:55:00Z"
REQUEST = UUID("a6542dd1-2db1-4534-8e02-4ee9a832147f")
RUN = "9d678597abfb4dfb90113a0c11af3d9b"
UNRELATED_RUN = "9d678597abfb4dfb90113a0c11af3d9a"
PATH = "/Users/private-person/secret.txt"
URL = "https://private-user:password@private.example/secret"
IDENTITY = BundleIdentity("0.1.0", "a" * 64, URL, 3, 32, 31, 5, 2, True, "1.0", "26.1")


def _members(data: bytes) -> dict[str, bytes]:
    with ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def _run_end(at: str, run_id: str) -> dict[str, object]:
    return {
        "at": at,
        "kind": "run_finalized",
        "run_id": run_id,
        "status": "failed",
        "duration_ms": 4.0,
        "code": "transient",
        "payload": PATH,
    }


def _sources(logs: Path) -> None:
    rows = [
        _run_end("2026-12-15T03:59:00Z", UNRELATED_RUN),
        {
            "at": "2026-12-15T04:54:59.899Z",
            "kind": "run_admitted",
            "run_id": RUN,
            "request_id": str(REQUEST),
            "outcome": "created",
        },
        _run_end(AT, RUN),
        _run_end(AT, UNRELATED_RUN),
    ]
    (logs / SINK_FILE_NAME).write_text(
        "".join(json.dumps(row) + "\n" for row in rows) + '{"not_complete":"private"'
    )
    (logs / "engine-install.log").write_text(PATH + "\n" + URL)
    (logs / "maxd.log").write_text(PATH + "\n" + URL)


def _report() -> ReportBody:
    return ReportBody.model_validate(
        {
            "id": UUID("9831f4a8-9326-4fdb-ba43-f91d3941b421"),
            "created_at": NOW,
            "note": PATH,
            "platform": "ios",
            "app_version": "1.0",
            "app_build": "31",
            "os_version": URL,
            "device_model": PATH,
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
                    "error_code": PATH,
                    "request_id": REQUEST,
                }
            ],
            "previous_session_events": [],
            "screenshot_jpeg": base64.b64encode(URL.encode()).decode(),
        }
    )


def test_shareable_members_hide_raw_and_encoded_canaries(tmp_path: Path) -> None:
    _sources(tmp_path)
    with open_sources(tmp_path) as files:
        archive = _members(build_bundle(files, NOW, IDENTITY, _report(), frozenset(), frozenset()))
    assert set(archive) == {"manifest.json", "report.json", "engine-lines.jsonl", "errors.json"}
    for content in archive.values():
        for canary in (URL, PATH):
            assert canary.encode() not in content
            assert base64.b64encode(canary.encode()) not in content
            assert quote(canary, safe="").encode() not in content
    lines = archive["engine-lines.jsonl"].splitlines()
    assert len(lines) == 2 and all(RUN.encode() in line for line in lines)
    assert archive["errors.json"].count(b'"transient"') == 1
    assert b'"invalid_lines":1' in archive["manifest.json"]
    assert b'"from":"2026-12-15T04:54:59.899000+00:00"' in archive["manifest.json"]


def test_plain_bundle_never_contains_a_report_and_stops_at_one_hour(tmp_path: Path) -> None:
    _sources(tmp_path)
    with open_sources(tmp_path) as files:
        result = _members(build_bundle(files, NOW, IDENTITY, None, frozenset(), frozenset()))
    assert "report.json" not in result
    assert len(result["engine-lines.jsonl"].splitlines()) == 3
    assert b"03:59:00" not in result["engine-lines.jsonl"]
    assert b"03:59:00" in result["manifest.json"]  # retained coverage, not selected lines


def test_limit_never_returns_a_truncated_zip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("maxd.diagnostics.bundle.MAX_BUNDLE_BYTES", 128)
    with open_sources(tmp_path) as files, pytest.raises(SourceTooLarge, match="bundle"):
        build_bundle(files, NOW, IDENTITY, None, frozenset(), frozenset())


def test_errors_are_limited_to_the_last_fifty_selected(tmp_path: Path) -> None:
    rows = [_run_end(f"2026-12-15T04:55:{index:02}Z", RUN) for index in range(55)]
    (tmp_path / SINK_FILE_NAME).write_text("".join(json.dumps(row) + "\n" for row in rows))
    with open_sources(tmp_path) as files:
        result = _members(build_bundle(files, NOW, IDENTITY, None, frozenset(), frozenset()))
    errors = result["errors.json"]
    assert errors.count(b'"transient"') == 50
    assert b"04:55:04" not in errors
    assert b"04:55:05" in errors and b"04:55:54" in errors
