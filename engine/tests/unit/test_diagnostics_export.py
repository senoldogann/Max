"""The diagnostics bundle: selection, the two flags, and what is never in it."""

import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from maxd.diagnostics.export import (
    BundleRequest,
    build_bundle,
    error_entries,
    in_window,
    install_tail,
    manifest,
    read_lines,
    report_member,
    report_request_ids,
    select_for_report,
)
from maxd.diagnostics.manifest import Selection, build, os_version, report_id, version
from maxd.problem_reports import ReportBody
from maxd.settings import Settings
from maxd.store.reports import ReportRow

CANARY = "CANARY-note-9f2a"
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def _settings(tmp_path: Path) -> Settings:
    return Settings.from_env(
        {"MAX_DATA_DIR": str(tmp_path / "data"), "MAX_LOG_DIR": str(tmp_path / "logs")}
    )


def _line(at: datetime, payload: dict[str, object]) -> bytes:
    body = {"at": at.isoformat(), **payload}
    return (json.dumps(body, separators=(",", ":")) + "\n").encode()


def _write_sink(settings: Settings, lines: list[bytes]) -> None:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    (settings.log_dir / "diagnostics.jsonl").write_bytes(b"".join(lines))


def _body(request_id: UUID, note: str) -> ReportBody:
    return ReportBody.model_validate(
        {
            "id": uuid4(),
            "created_at": datetime(2026, 12, 12, 10, tzinfo=UTC),
            "note": note,
            "platform": "ios",
            "app_version": "1.2.3",
            "app_build": "456",
            "os_version": "18.2",
            "device_model": "iPhone17,1",
            "api_version": 3,
            "connection": "live",
            "screen": "chat",
            "events": [
                {
                    "kind": "http",
                    "at": datetime(2026, 12, 12, 10, tzinfo=UTC),
                    "method": "POST",
                    "route": "/v1/conversations/chat/messages",
                    "status": 500,
                    "ms": 12.5,
                    "request_id": request_id,
                }
            ],
            "previous_session_events": [],
        }
    )


def _row(request_id: UUID, note: str, screenshot: Path | None) -> ReportRow:
    body = _body(request_id, note)
    return ReportRow(
        body_json=body.model_dump_json(by_alias=True, exclude={"screenshot_jpeg"}),
        device_id=1,
        engine_version="0.1.0",
        received_at="2026-12-12T10:00:00+00:00",
        body_sha256="0" * 64,
        status="open",
        closed_by=None,
        closed_at=None,
        has_screenshot=screenshot is not None,
        screenshot_path=screenshot,
    )


def _request_lines(request_id: str, run_id: str, at: datetime) -> list[bytes]:
    return [
        _line(
            at,
            {
                "kind": "run_admitted",
                "request_id": request_id,
                "run_id": run_id,
                "outcome": "created",
            },
        ),
        _line(
            at,
            {
                "kind": "tool_step",
                "run_id": run_id,
                "tool": "web_fetch",
                "outcome": "error",
                "duration_ms": 1.0,
                "code": "timed_out",
            },
        ),
        _line(
            at,
            {
                "kind": "request_answered",
                "request_id": request_id,
                "method": "POST",
                "route": "/v1/conversations/{conversation_id}/messages",
                "status": 500,
                "duration_ms": 3.0,
                "code": None,
            },
        ),
    ]


def test_a_plain_export_takes_the_last_hour_only(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request_id = str(uuid4())
    recent = _request_lines(request_id, "run-1", datetime.now(UTC) - timedelta(minutes=5))
    old = _request_lines(str(uuid4()), "run-old", datetime.now(UTC) - timedelta(hours=3))
    _write_sink(settings, [*old, *recent])

    path = build_bundle(settings, BundleRequest(tmp_path / "bundle.zip", None, False, False), None)

    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == [
            "manifest.json",
            "engine-lines.jsonl",
            "errors.json",
            "install.log.tail",
        ]
        written = [
            json.loads(raw) for raw in archive.read("engine-lines.jsonl").decode().splitlines()
        ]
        written_manifest = json.loads(archive.read("manifest.json"))
    assert len(written) == 3
    assert {line["run_id"] for line in written if "run_id" in line} == {"run-1"}
    assert written_manifest["format"] == 1
    assert written_manifest["selection"]["kind"] == "last_hour"
    assert written_manifest["report_id"] == "<other>"


def test_the_report_selects_its_requests_and_their_runs(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request_id = uuid4()
    at = datetime.now(UTC) - timedelta(minutes=5)
    lines = _request_lines(str(request_id), "run-1", at)
    lines += _request_lines(str(uuid4()), "run-2", at)
    _write_sink(settings, lines)

    row = _row(request_id, CANARY, None)
    selected = select_for_report(read_lines(settings.log_dir), report_request_ids(row))

    assert [line["kind"] for line in selected] == ["run_admitted", "tool_step", "request_answered"]
    assert {line["run_id"] for line in selected if "run_id" in line} == {"run-1"}
    assert selected[-1]["request_id"] == str(request_id)


def test_the_window_keeps_the_lines_it_names(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    inside = datetime(2026, 12, 12, 11, 30, tzinfo=UTC)
    outside = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
    _write_sink(
        settings,
        [_line(inside, {"kind": "run_admitted"}), _line(outside, {"kind": "run_admitted"})],
    )

    kept = in_window(
        read_lines(settings.log_dir), Selection("last_hour", NOW - timedelta(hours=1), NOW)
    )

    assert [line["at"] for line in kept] == [inside.isoformat()]


def test_the_note_leaves_only_with_the_flag(tmp_path: Path) -> None:
    request_id = uuid4()
    row = _row(request_id, CANARY, None)
    settings = _settings(tmp_path)
    _write_sink(settings, _request_lines(str(request_id), "run-1", datetime.now(UTC)))

    assert CANARY.encode() not in report_member(row, False)
    assert CANARY.encode() in report_member(row, True)

    plain = build_bundle(
        settings, BundleRequest(tmp_path / "plain.zip", request_id, False, False), row
    )
    opened = build_bundle(
        settings, BundleRequest(tmp_path / "open.zip", request_id, True, False), row
    )

    with zipfile.ZipFile(plain) as archive:
        assert all(CANARY.encode() not in archive.read(name) for name in archive.namelist())
    with zipfile.ZipFile(opened) as archive:
        assert CANARY.encode() in archive.read("report.json")
        assert "report.json" in archive.namelist()


def test_the_screenshot_leaves_only_with_the_flag(tmp_path: Path) -> None:
    request_id = uuid4()
    image = tmp_path / f"{uuid4()}.jpg"
    image.write_bytes(b"\xff\xd8\xffjpg")
    row = _row(request_id, CANARY, image)
    settings = _settings(tmp_path)
    _write_sink(settings, _request_lines(str(request_id), "run-1", datetime.now(UTC)))

    without = build_bundle(
        settings, BundleRequest(tmp_path / "a.zip", request_id, False, False), row
    )
    with_image = build_bundle(
        settings, BundleRequest(tmp_path / "b.zip", request_id, False, True), row
    )

    with zipfile.ZipFile(without) as archive:
        assert "screenshot.jpg" not in archive.namelist()
    with zipfile.ZipFile(with_image) as archive:
        assert archive.read("screenshot.jpg") == b"\xff\xd8\xffjpg"


def test_a_missing_report_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request = BundleRequest(tmp_path / "no.zip", uuid4(), False, False)

    try:
        build_bundle(settings, request, None)
    except LookupError as error:
        assert "Problem report not found" in str(error)
    else:
        raise AssertionError("a missing report built a bundle")
    assert not (tmp_path / "no.zip").exists()


def test_errors_json_carries_the_last_codes_of_the_bundle() -> None:
    lines: list[dict[str, object]] = [
        {"at": "2026-12-12T10:00:00+00:00", "kind": "tool_step", "code": "timed_out"}
        for _ in range(60)
    ]
    lines.append({"at": "2026-12-12T10:00:01+00:00", "kind": "tool_step", "code": "gone_code"})

    entries = error_entries(lines)

    assert len(entries) == 50
    assert entries[-1]["code"] == "<other>"
    assert sum(entry["code"] == "timed_out" for entry in entries) == 49


def test_the_install_tail_is_bounded(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    (settings.log_dir / "engine-install.log").write_text(
        "\n".join(f"line {number}" for number in range(200))
    )

    tail = install_tail(settings.log_dir)

    assert tail.startswith(b"line 150")
    assert len(tail.splitlines()) == 50
    assert len(tail) <= 8 * 1024


def test_every_manifest_string_is_typed() -> None:
    assert version("1.2.3") == "1.2.3"
    assert version("1.2.3 latest") == "<other>"
    assert version(None) == "<other>"
    assert build("0123456789abcdef") == "0123456789abcdef"
    assert build("not a build id") == "<other>"
    assert os_version("18.2") == "18.2"
    assert os_version("<script>") == "<other>"
    assert report_id(str(uuid4())) != "<other>"
    assert report_id("../../etc/passwd") == "<other>"


def test_the_manifest_names_no_report_without_one(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    selection = Selection("last_hour", NOW - timedelta(hours=1), NOW)

    written = manifest(settings, selection, None).as_json()

    assert written["report_id"] == "<other>"
    assert written["app_version"] == "<other>"
    assert written["os_version"] == "<other>"
    assert written["api_version"] == 3
