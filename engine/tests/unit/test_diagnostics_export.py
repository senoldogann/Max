"""The diagnostics bundle: selection, the typed lines, and the manifest."""

import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from maxd.diagnostics.export import (
    BundleRequest,
    Line,
    build_bundle,
    error_entries,
    in_window,
    read_sink,
    report_request_ids,
    report_window,
    select_for_report,
)
from maxd.diagnostics.lines import RequestAnswered, RunAdmitted, ToolStep
from maxd.diagnostics.manifest import (
    Selection,
    app_build,
    build,
    coding_path,
    device_model,
    os_version,
    report_id,
    route,
    screen,
    token,
    type_name,
    version,
)
from maxd.diagnostics.sink import DiagnosticsSink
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


def _body(request_id: UUID) -> ReportBody:
    return ReportBody.model_validate(
        {
            "id": uuid4(),
            "created_at": datetime(2026, 12, 12, 10, tzinfo=UTC),
            "note": CANARY,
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


def _row(request_id: UUID, screenshot: Path | None) -> ReportRow:
    body = _body(request_id)
    return ReportRow(
        body_json=body.model_dump_json(by_alias=True, exclude={"screenshot_jpeg"}),
        device_id=1,
        engine_version="0.1.0",
        received_at="2026-12-12T10:00:00+00:00",
        body_sha256="0" * 64,
        status="open",
        closed_by="CANARY-closedby",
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
    run = uuid4().hex
    recent = _request_lines(request_id, run, datetime.now(UTC) - timedelta(minutes=5))
    old = _request_lines(str(uuid4()), uuid4().hex, datetime.now(UTC) - timedelta(hours=3))
    _write_sink(settings, [*old, *recent])

    request = BundleRequest(tmp_path / "bundle.zip", None, False, False, False)
    path = build_bundle(settings, request, None)

    with zipfile.ZipFile(path) as archive:
        assert archive.namelist() == ["manifest.json", "engine-lines.jsonl", "errors.json"]
        written = [
            json.loads(raw) for raw in archive.read("engine-lines.jsonl").decode().splitlines()
        ]
        written_manifest = json.loads(archive.read("manifest.json"))
    assert len(written) == 3
    assert {line["run_id"] for line in written if "run_id" in line} == {run}
    assert written_manifest["format"] == 1
    assert written_manifest["selection"]["kind"] == "last_hour"
    assert written_manifest["report_id"] == "<other>"
    assert written_manifest["lines"] == {"selected": 3, "skipped": 0, "dropped": 0}


def test_the_report_selects_its_requests_and_their_runs(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request_id = uuid4()
    run = uuid4().hex
    at = datetime.now(UTC) - timedelta(minutes=5)
    lines = _request_lines(str(request_id), run, at)
    lines += _request_lines(str(uuid4()), uuid4().hex, at)
    _write_sink(settings, lines)

    row = _row(request_id, None)
    selected = select_for_report(read_sink(settings.log_dir).lines, report_request_ids(row))

    assert [line["kind"] for line in selected] == ["run_admitted", "tool_step", "request_answered"]
    assert {line["run_id"] for line in selected if "run_id" in line} == {run}
    assert selected[-1]["request_id"] == str(request_id)


def test_a_line_of_an_unknown_kind_or_field_is_left_out(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    at = datetime.now(UTC)
    _write_sink(
        settings,
        [
            _line(
                at,
                {
                    "kind": "run_admitted",
                    "request_id": "r",
                    "run_id": "run-1",
                    "outcome": "created",
                    "error_text": "CANARY-newfield",
                },
            ),
            _line(at, {"kind": "handoff", "run_id": "run-1", "error_text": CANARY}),
        ],
    )

    sink = read_sink(settings.log_dir)

    assert sink.dropped == 1
    assert sink.skipped == 0
    assert "error_text" not in sink.lines[0]
    assert set(sink.lines[0]) == {"at", "kind", "request_id", "run_id", "outcome"}


def test_a_naive_time_is_skipped_not_fatal(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _write_sink(
        settings,
        [
            _line(datetime(2026, 12, 12, 11, 0), {"kind": "run_admitted"}),
            _line(datetime.now(UTC), {"kind": "run_admitted"}),
            b"not json\n",
        ],
    )

    request = BundleRequest(tmp_path / "bundle.zip", None, False, False, False)
    path = build_bundle(settings, request, None)

    with zipfile.ZipFile(path) as archive:
        written = [
            json.loads(raw) for raw in archive.read("engine-lines.jsonl").decode().splitlines()
        ]
        written_manifest = json.loads(archive.read("manifest.json"))
    assert len(written) == 1
    assert written_manifest["lines"] == {"selected": 1, "skipped": 2, "dropped": 0}


def test_the_window_keeps_the_lines_it_names(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    inside = datetime(2026, 12, 12, 11, 30, tzinfo=UTC)
    outside = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
    _write_sink(
        settings,
        [_line(inside, {"kind": "run_admitted"}), _line(outside, {"kind": "run_admitted"})],
    )

    kept = in_window(
        read_sink(settings.log_dir).lines, Selection("last_hour", NOW - timedelta(hours=1), NOW)
    )

    assert [line["at"] for line in kept] == [inside.isoformat()]


def test_the_report_window_is_the_lines_own_times() -> None:
    early = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    late = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    lines: list[Line] = [{"at": late.isoformat(), "kind": "tool_step"}, {"at": early.isoformat()}]

    window = report_window(lines)

    assert window.kind == "report"
    assert (window.start, window.end) == (early, late)
    assert report_window([]) == Selection("report", None, None)


def test_errors_json_carries_the_last_codes_of_the_bundle() -> None:
    lines: list[dict[str, object]] = [
        {"at": "2026-12-12T10:00:00+00:00", "kind": "tool_step", "code": "timed_out"}
        for _ in range(60)
    ]
    lines.append({"at": "2026-12-12T10:00:01+00:00", "kind": "tool_step", "code": "gone_code"})

    entries = error_entries(lines)

    assert len(entries) == 50
    assert entries[-1].code == "<other>"
    assert sum(entry.code == "timed_out" for entry in entries) == 49


def test_every_manifest_string_is_typed() -> None:
    assert version("1.2.3") == "1.2.3"
    assert version("1.2.3 latest") == "<other>"
    assert version(None) == "<other>"
    assert build("a" * 64) == "a" * 64
    assert build("0123456789abcdef") == "<other>"
    assert build("/tmp/build-id") == "<other>"
    assert os_version("18.2") == "18.2"
    assert os_version("18.2/../x") == "<other>"
    assert os_version("<script>") == "<other>"
    assert report_id(str(uuid4())) != "<other>"
    assert report_id("../../etc/passwd") == "<other>"
    assert route("/v1/conversations/{conversation_id}/messages") != "<other>"
    assert route("/v1/conversations/x?q=1") == "<other>"
    assert token("run_event_decode_failed") != "<other>"
    assert token("CANARY detail host.tailnet.ts.net") == "<other>"
    assert device_model("iPhone17,1") != "<other>"
    assert device_model("CANARY-devicename") == "<other>"
    assert app_build("456") == "456"
    assert app_build("CANARY-build") == "<other>"
    assert screen("chat.messages") != "<other>"
    assert screen("CANARY-screen") == "<other>"
    assert type_name("RunEvent") == "RunEvent"
    assert type_name("CANARY type") == "<other>"
    assert coding_path("events.email") != "<other>"
    assert coding_path("CANARY-codingpath") == "<other>"


def test_the_manifest_names_no_report_without_one(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request = BundleRequest(tmp_path / "bundle.zip", None, False, False, False)

    path = build_bundle(settings, request, None)

    with zipfile.ZipFile(path) as archive:
        written = json.loads(archive.read("manifest.json"))
    assert written["report_id"] == "<other>"
    assert written["app_version"] == "<other>"
    assert written["os_version"] == "<other>"
    assert written["api_version"] == 3


def test_the_counts_name_what_the_report_selected(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    request_id = uuid4()
    at = datetime.now(UTC)
    _write_sink(
        settings,
        [
            *_request_lines(str(request_id), uuid4().hex, at),
            *_request_lines(str(uuid4()), uuid4().hex, at),
            _line(at, {"kind": "unknown_kind"}),
        ],
    )

    request = BundleRequest(tmp_path / "bundle.zip", request_id, False, False, False)
    path = build_bundle(settings, request, _row(request_id, None))

    with zipfile.ZipFile(path) as archive:
        written = json.loads(archive.read("manifest.json"))
    assert written["selection"]["kind"] == "report"
    assert written["selection"]["from"] is not None
    assert written["lines"] == {"selected": 3, "skipped": 0, "dropped": 1}


def test_a_sink_written_report_selects_its_run(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    clock = lambda: datetime.now(UTC)  # noqa: E731
    sink = DiagnosticsSink(settings.log_dir, clock)
    request_id = str(uuid4())
    run = uuid4().hex
    sink.write(RunAdmitted(request_id, run, "created"))
    sink.write(ToolStep(run, "web_fetch", "ok", 1.0, None))
    sink.write(
        RequestAnswered(
            request_id, "POST", "/v1/conversations/{conversation_id}/messages", 200, 3.0, None
        )
    )

    key = UUID(request_id)
    request = BundleRequest(tmp_path / "bundle.zip", key, False, False, False)
    path = build_bundle(settings, request, _row(key, None))

    with zipfile.ZipFile(path) as archive:
        written = [
            json.loads(raw) for raw in archive.read("engine-lines.jsonl").decode().splitlines()
        ]
    assert [line["kind"] for line in written] == [
        "run_admitted",
        "tool_step",
        "request_answered",
    ]
    assert sink.failures == 0
