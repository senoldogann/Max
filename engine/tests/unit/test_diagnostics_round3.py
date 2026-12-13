"""Round 3 of task 366 part 2: value checks, the patterns, and the refusals."""

import json
import zipfile
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote
from uuid import UUID, uuid4

import pytest

from maxd.diagnostics.engine_line import Line, project
from maxd.diagnostics.export import (
    BundleRequest,
    MissingDestinationFolder,
    ScreenshotMissing,
    build_bundle,
    engine_build,
    select_for_report,
)
from maxd.diagnostics.export_cli import run as diagnostics_run
from maxd.diagnostics.install_log import cleaned, home_spellings
from maxd.diagnostics.manifest import (
    conversation_id,
    model_name,
    os_version,
    provider_name,
    route,
    screen,
    token,
    tool_name,
    type_name,
)
from maxd.problem_reports import ReportBody
from maxd.report_cli import run as reports_run
from maxd.settings import Settings
from maxd.store.reports import ReportRow, ReportStore, UnreadableReport

AT = "2026-12-12T10:00:00+00:00"


def _settings(tmp_path: Path) -> Settings:
    return Settings.from_env(
        {"MAX_DATA_DIR": str(tmp_path / "data"), "MAX_LOG_DIR": str(tmp_path / "logs")}
    )


def _body(request_id: UUID, previous: list[dict[str, object]]) -> ReportBody:
    at = datetime(2026, 12, 12, 10, tzinfo=UTC)
    return ReportBody.model_validate(
        {
            "id": uuid4(),
            "created_at": at,
            "note": "note",
            "platform": "ios",
            "app_version": "1.2.3",
            "app_build": "456",
            "os_version": "26.1",
            "device_model": "iPhone17,1",
            "api_version": 3,
            "connection": "live",
            "screen": "chat.messages",
            "conversation_id": uuid4().hex,
            "events": [],
            "previous_session_events": previous,
        }
    )


def _row(body: ReportBody, image: Path | None) -> ReportRow:
    return ReportRow(
        body_json=body.model_dump_json(by_alias=True, exclude={"screenshot_jpeg"}),
        device_id=1,
        engine_version="0.1.0",
        received_at=AT,
        body_sha256="0" * 64,
        status="open",
        closed_by=None,
        closed_at=None,
        has_screenshot=image is not None,
        screenshot_path=image,
    )


def test_a_kept_line_keeps_its_real_values() -> None:
    line: Line = {
        "at": AT,
        "kind": "tool_step",
        "run_id": uuid4().hex,
        "tool": "web_fetch",
        "outcome": "ok",
        "duration_ms": 12.5,
        "code": None,
    }

    assert project(line) == line


def test_a_value_that_does_not_fit_its_field_becomes_other() -> None:
    line: Line = {
        "at": AT,
        "kind": "tool_step",
        "run_id": "run-1",
        "tool": "/Users/canary/x",
        "outcome": "maybe",
        "duration_ms": "12",
        "code": "made_up",
    }

    assert project(line) == {
        "at": AT,
        "kind": "tool_step",
        "run_id": "<other>",
        "tool": "<other>",
        "outcome": "<other>",
        "duration_ms": "<other>",
        "code": "<other>",
    }


def test_a_bool_is_not_a_number() -> None:
    line: Line = {
        "at": AT,
        "kind": "provider_call",
        "run_id": uuid4().hex,
        "provider": "opencode-go",
        "model": "glm-5.3-flash",
        "duration_ms": True,
        "status": None,
        "code": None,
        "tokens_in": True,
        "tokens_out": None,
    }

    projected = project(line)

    assert projected is not None
    assert projected["duration_ms"] == "<other>"
    assert projected["tokens_in"] == "<other>"
    assert projected["provider"] == "opencode-go"


def test_a_line_whose_run_id_is_not_an_id_does_not_select_a_run() -> None:
    at = datetime.now(UTC).isoformat()
    request_id = str(uuid4())
    lines: list[Line] = [
        {"at": at, "kind": "run_admitted", "request_id": request_id, "run_id": "run-1"},
        {"at": at, "kind": "tool_step", "run_id": "run-1", "tool": "web_fetch"},
    ]

    selected = select_for_report([project(line) or {} for line in lines], {request_id})

    assert [line["kind"] for line in selected] == ["run_admitted"]


def test_every_engine_route_template_passes() -> None:
    schema = (Path(__file__).resolve().parents[2] / "openapi.json").read_text(encoding="utf-8")

    for path in json.loads(schema)["paths"]:
        assert route(path) != "<other>", path


def test_the_apps_real_values_pass_the_patterns() -> None:
    # MacReportCenter.swift sends ProcessInfo's own "Version 26.1 (Build 25B78)".
    assert os_version("Version 26.1 (Build 25B78)") == "Version 26.1 (Build 25B78)"
    assert os_version("26.1") == "26.1"
    # MaxClient+Transport.swift sends url_\(URLError.code.rawValue), a negative code.
    assert token("url_-1009") == "url_-1009"
    assert token("url_-1001") == "url_-1001"
    # String(describing:) of a generic, and the empty type of a key-not-found error.
    assert type_name("Array<RunEvent>") == "Array<RunEvent>"
    assert type_name("Dictionary<String, Any>") == "Dictionary<String, Any>"
    assert type_name("Optional<Int>") == "Optional<Int>"
    assert type_name("") == ""
    # A top-level array's path starts with an index.
    assert token("retry_2") == "retry_2"
    # The app's own screen bound allows a dot inside a name.
    assert screen("chat.messages") == "chat.messages"
    assert screen("chat.live_browser2") == "chat.live_browser2"


def test_the_patterns_refuse_a_filled_path_a_host_name_and_a_name() -> None:
    assert route("/v1/memory/diary.md") == "<other>"
    assert route("/v1/files/<host name>") == "<other>"
    assert route("/v1/../../etc/passwd") == "<other>"
    assert route("/v1/conversations/0f3a9c2b7d4e5f6a7b8c9d0e1f2a3b4c") == "<other>"
    assert screen("canaryscreen.tailnet.ts.net") == "<other>"
    assert screen("name.example.dev") == "<other>"
    assert token("a b") == "<other>"
    assert token("host.tailnet.ts.net") == "<other>"
    assert type_name("/Users/canary/x") == "<other>"
    assert tool_name("canary tool") == "<other>"
    assert provider_name("openai") == "<other>"
    assert model_name("model with space") == "<other>"


def test_a_conversation_id_the_store_made_passes() -> None:
    from maxd.store.conversations import _new_id  # pyright: ignore[reportPrivateUsage]

    made = _new_id()

    assert conversation_id(made) == made
    assert conversation_id(str(uuid4())) == "<other>"


def test_a_build_id_that_is_not_utf8_is_other(tmp_path: Path) -> None:
    path = tmp_path / "build-id"
    path.write_bytes(b"\xff\xfe" + b"a" * 62)

    assert engine_build(path) == "<other>"


def test_the_previous_session_events_are_typed_too(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    at = datetime(2026, 12, 12, 10, tzinfo=UTC)
    body = _body(
        uuid4(),
        [
            {
                "kind": "http",
                "at": at,
                "method": "GET",
                "route": "/v1/CANARY?q=1",
                "status": 500,
                "ms": 1.0,
            },
            {"kind": "stream", "at": at, "event": "disconnect", "detail": "CANARY host"},
        ],
    )
    row = _row(body, None)
    request = BundleRequest(tmp_path / "bundle.zip", body.id, False, False, False)

    path = build_bundle(settings, request, row)

    with zipfile.ZipFile(path) as archive:
        report = json.loads(archive.read("report.json"))
    assert "CANARY" not in json.dumps(report)
    http_event, stream_event = report["previous_session_events"]
    assert http_event["route"] == "<other>"
    assert stream_event["detail"] == "<other>"
    assert report["conversation_id"] == body.conversation_id


def test_the_screenshot_leaves_only_with_the_flag(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    image = tmp_path / "reports" / f"{uuid4()}.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"\xff\xd8\xffjpg")
    body = _body(uuid4(), [])
    row = _row(body, image)

    without = build_bundle(
        settings, BundleRequest(tmp_path / "a.zip", body.id, False, False, False), row
    )
    opened = build_bundle(
        settings, BundleRequest(tmp_path / "b.zip", body.id, False, True, False), row
    )

    with zipfile.ZipFile(without) as archive:
        assert "screenshot.jpg" not in archive.namelist()
    with zipfile.ZipFile(opened) as archive:
        assert "screenshot.jpg" in archive.namelist()


def test_a_screenshot_that_is_gone_is_refused(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    body = _body(uuid4(), [])
    row = replace(_row(body, None), has_screenshot=True, screenshot_path=None)
    destination = tmp_path / "bundle.zip"
    request = BundleRequest(destination, body.id, False, True, False)

    with pytest.raises(ScreenshotMissing) as refused:
        build_bundle(settings, request, row)
    assert str(body.id) in str(refused.value)
    assert "--with-screenshot" in str(refused.value)
    assert not destination.exists()


def test_a_destination_in_a_folder_that_is_not_there_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "missing"
    request = BundleRequest(folder / "bundle.zip", None, False, False, False)

    with pytest.raises(MissingDestinationFolder) as refused:
        build_bundle(_settings(tmp_path), request, None)
    assert str(folder) in str(refused.value)
    assert not folder.exists()


def test_the_encoded_home_spelling_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "CANARY USER"
    monkeypatch.setenv("HOME", str(home))
    encoded = quote(str(home), safe="/")

    assert cleaned(f"{encoded}/Library/Application", home_spellings()) == "~/Library/Application"


def test_a_folder_that_is_not_there_is_refused_by_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "missing" / "bundle.zip"

    code = diagnostics_run(["--out", str(out)], _settings(tmp_path))

    assert code == 1
    assert str(out.parent) in capsys.readouterr().err
    assert not out.parent.exists()


def _refuse(*_args: object, **_kwargs: object) -> Path:
    raise ScreenshotMissing("The screenshot of report 5 is missing.")


def _a_stored_report(_self: ReportStore, _key: UUID) -> object:
    """Some stored report; the bundle is what the test refuses."""
    return object()


class _StoreWithOneReport:
    """A store whose one report is there; the bundle is what the test refuses."""

    def __init__(self, *_args: object) -> None:
        pass

    def show_read_only(self, _key: object) -> object:
        return object()


def test_the_export_says_why_the_screenshot_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(tmp_path)
    settings.data_dir.mkdir(parents=True)
    settings.database_path.write_bytes(b"")
    monkeypatch.setattr("maxd.diagnostics.export_cli.ReportStore", _StoreWithOneReport)
    monkeypatch.setattr("maxd.diagnostics.export_cli.build_bundle", _refuse)

    code = diagnostics_run(["--out", str(tmp_path / "b.zip"), "--report", str(uuid4())], settings)

    assert code == 1
    assert capsys.readouterr().err.strip() == "The screenshot of report 5 is missing."


def test_maxd_reports_export_says_why_the_screenshot_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(tmp_path)
    settings.data_dir.mkdir(parents=True)
    settings.database_path.write_bytes(b"")
    monkeypatch.setattr(ReportStore, "show_read_only", _a_stored_report)
    monkeypatch.setattr("maxd.report_cli.build_bundle", _refuse)

    code = reports_run(["export", str(uuid4()), "--out", str(tmp_path / "b.zip")], settings)

    assert code == 1
    assert capsys.readouterr().err.strip() == "The screenshot of report 5 is missing."


def _unreadable(*_args: object, **_kwargs: object) -> object:
    raise UnreadableReport("Report 5 was written by another version of Max.")


def test_the_export_says_why_the_report_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(tmp_path)
    settings.data_dir.mkdir(parents=True)
    settings.database_path.write_bytes(b"")
    monkeypatch.setattr("maxd.diagnostics.export_cli.ReportStore", _StoreWithOneReport)
    monkeypatch.setattr(_StoreWithOneReport, "show_read_only", _unreadable)

    code = diagnostics_run(["--out", str(tmp_path / "b.zip"), "--report", str(uuid4())], settings)

    assert code == 1
    assert capsys.readouterr().err.strip() == "Report 5 was written by another version of Max."


def test_text_in_the_app_logs_never_leaves(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    for name in ("maxd.log", "agent.log"):
        (settings.log_dir / name).write_text("CANARY app log text\n", encoding="utf-8")

    path = build_bundle(
        settings, BundleRequest(tmp_path / "bundle.zip", None, False, False, False), None
    )

    with zipfile.ZipFile(path) as archive:
        assert "maxd.log" not in archive.namelist()
        assert "agent.log" not in archive.namelist()
        for name in archive.namelist():
            assert b"CANARY" not in archive.read(name)
