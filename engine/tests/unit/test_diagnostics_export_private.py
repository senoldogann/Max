"""What the bundle never carries by default: free text, paths, URLs, the log."""

import json
import os
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from maxd.diagnostics.export import (
    BundleRequest,
    build_bundle,
    open_temporary,
    temporary_name,
    write_bundle,
)
from maxd.diagnostics.install_log import cleaned, home_spellings, install_tail
from maxd.problem_reports import ReportBody
from maxd.settings import Settings
from maxd.store.reports import ReportRow

CANARY = "CANARY-note-9f2a"


def _settings(tmp_path: Path) -> Settings:
    return Settings.from_env(
        {"MAX_DATA_DIR": str(tmp_path / "data"), "MAX_LOG_DIR": str(tmp_path / "logs")}
    )


def _body(request_id: UUID) -> ReportBody:
    at = datetime(2026, 12, 12, 10, tzinfo=UTC)
    return ReportBody.model_validate(
        {
            "id": uuid4(),
            "created_at": at,
            "note": CANARY,
            "platform": "ios",
            "app_version": "CANARY-version",
            "app_build": "CANARY-build",
            "os_version": "CANARY-os",
            "device_model": "CANARY-devicename",
            "api_version": 3,
            "connection": "live",
            "screen": "chat.messages",
            "conversation_id": "CANARY-conv",
            "events": [
                {
                    "kind": "http",
                    "at": at,
                    "method": "POST",
                    "route": "/v1/conversations/CANARY-path?q=CANARY-query",
                    "status": 500,
                    "ms": 1.0,
                    "error_code": "CANARY-errorcode",
                    "request_id": request_id,
                },
                {
                    "kind": "stream",
                    "at": at,
                    "event": "disconnect",
                    "detail": "CANARY-detail host.tailnet.ts.net",
                },
                {
                    "kind": "connection",
                    "at": at,
                    "from": "live",
                    "to": "lost",
                    "reason": "CANARY-reason 100.64.1.2",
                },
                {
                    "kind": "decode",
                    "at": at,
                    "type": "CANARY type",
                    "coding_path": "CANARY-codingpath",
                },
                {"kind": "screen", "at": at, "screen": "chat.messages"},
                {"kind": "poll", "at": at, "route": "/CANARY-pollroute", "status": 500, "count": 1},
            ],
            "previous_session_events": [],
        }
    )


def _row(request_id: UUID, image: Path | None) -> ReportRow:
    body = _body(request_id)
    return ReportRow(
        body_json=body.model_dump_json(by_alias=True, exclude={"screenshot_jpeg"}),
        device_id=1,
        engine_version="0.1.0",
        received_at="2026-12-12T10:00:00+00:00",
        body_sha256="0" * 64,
        status="closed",
        closed_by="CANARY-closedby",
        closed_at="2026-12-12T11:00:00+00:00",
        has_screenshot=image is not None,
        screenshot_path=image,
    )


def _bundle(
    tmp_path: Path,
    request_id: UUID,
    image: Path | None,
    with_note: bool,
    with_install_log: bool,
) -> dict[str, bytes]:
    settings = _settings(tmp_path)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    at = datetime.now(UTC)
    (settings.log_dir / "diagnostics.jsonl").write_text(
        json.dumps(
            {
                "at": at.isoformat(),
                "kind": "run_admitted",
                "request_id": str(request_id),
                "run_id": "run-1",
                "outcome": "created",
            }
        )
        + "\n"
    )
    name = f"bundle-{with_note}-{with_install_log}-{image is not None}.zip"
    request = BundleRequest(
        tmp_path / name, request_id, with_note, image is not None, with_install_log
    )
    path = build_bundle(settings, request, _row(request_id, image))
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_no_free_text_leaves_without_the_note_flag(tmp_path: Path) -> None:
    image = tmp_path / "reports" / f"{uuid4()}.jpg"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"\xff\xd8\xffjpg")

    members = _bundle(tmp_path, uuid4(), image, False, False)

    for data in members.values():
        assert CANARY.encode() not in data
        assert str(image).encode() not in data
        assert b"CANARY-version" not in data
        assert b"CANARY-build" not in data
        assert b"CANARY-os" not in data
        assert b"CANARY-devicename" not in data
        assert b"CANARY-conv" not in data
    report = json.loads(members["report.json"])
    assert "note" not in report
    assert "closed_by" not in report
    assert "screenshot_path" not in report
    assert "screenshot.jpg" in members
    assert [event["kind"] for event in report["events"]] == [
        "http",
        "stream",
        "connection",
        "decode",
        "screen",
        "poll",
    ]


def test_every_report_body_field_is_typed(tmp_path: Path) -> None:
    members = _bundle(tmp_path, uuid4(), None, False, False)

    report = json.loads(members["report.json"])
    http, stream, connection, decode, _, poll = report["events"]
    assert http["route"] == "<other>"
    assert http["error_code"] == "<other>"
    assert stream["detail"] == "<other>"
    assert connection["reason"] == "<other>"
    assert decode["type"] == "<other>"
    assert decode["coding_path"] == "<other>"
    assert poll["route"] == "<other>"
    assert report["device_model"] == "<other>"
    assert report["app_build"] == "<other>"
    assert report["conversation_id"] == "<other>"
    assert report["app_version"] == "<other>"
    assert report["os_version"] == "<other>"
    assert report["screen"] == "chat.messages"
    assert report["id"] == report["id"].lower()
    assert len(report["id"]) == 36
    assert report["body_sha256"] == "0" * 64
    assert report["status"] == "closed"


def test_the_note_and_closed_by_leave_only_with_the_flag(tmp_path: Path) -> None:
    key = uuid4()
    opened = _bundle(tmp_path, key, None, True, False)

    report = json.loads(opened["report.json"])
    assert report["note"] == CANARY
    assert report["closed_by"] == "CANARY-closedby"
    assert "screenshot_path" not in report
    assert report["status"] == "closed"
    assert report["closed_at"] == "2026-12-12T11:00:00+00:00"


def test_the_install_log_leaves_only_with_the_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "CANARY USER"
    monkeypatch.setenv("HOME", str(home))
    settings = _settings(tmp_path)
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    (settings.log_dir / "engine-install.log").write_text(
        "\n".join(
            [
                f"{home}/Library/Application",
                f"file://{home}/Library/Application%20Support/Max/engine)",
                "https://files.pythonhosted.org/packages/xx/CANARY-url.whl?token=CANARY-query",
                "/Users/CANARYUSER/Library/Application",
            ]
        )
    )
    key = uuid4()
    without = _bundle(tmp_path, key, None, False, False)
    opened = _bundle(tmp_path, key, None, False, True)

    assert "install.log.tail" not in without
    tail = opened["install.log.tail"].decode()
    assert "CANARY USER" not in tail
    assert "CANARYUSER" not in tail
    assert "https://" not in tail
    assert "token=" not in tail
    assert tail.splitlines()[0] == "~/Library/Application"
    assert tail.splitlines()[1] == "<url>"
    assert tail.splitlines()[2] == "<url>"
    assert tail.splitlines()[3] == "/Users/<user>/Library/Application"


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


def test_cleaned_removes_every_spelling_without_a_log() -> None:
    spellings = home_spellings()

    assert cleaned("/Users/someone/else", spellings) == "/Users/<user>/else"
    assert cleaned("see https://example.test/x?y=1", spellings) == "see <url>"


def test_an_existing_destination_is_refused(tmp_path: Path) -> None:
    destination = tmp_path / "bundle.zip"
    destination.write_bytes(b"not a zip")
    request = BundleRequest(destination, None, False, False, False)

    with pytest.raises(FileExistsError):
        build_bundle(_settings(tmp_path), request, None)
    assert destination.read_bytes() == b"not a zip"
    assert sorted(tmp_path.glob(".*.tmp")) == []


def test_a_symlink_at_the_destination_is_refused(tmp_path: Path) -> None:
    victim = tmp_path / "victim.zip"
    victim.write_bytes(b"keep")
    destination = tmp_path / "bundle.zip"
    destination.symlink_to(victim)
    request = BundleRequest(destination, None, False, False, False)

    with pytest.raises(FileExistsError):
        build_bundle(_settings(tmp_path), request, None)
    assert victim.read_bytes() == b"keep"


def test_the_temporary_file_is_private_before_any_byte(tmp_path: Path) -> None:
    destination = tmp_path / "bundle.zip"
    temporary = temporary_name(destination)

    descriptor = open_temporary(temporary)

    try:
        assert os.fstat(descriptor).st_mode & 0o777 == 0o600
        assert temporary.name.startswith(".bundle.zip.")
        assert temporary.stat().st_size == 0
        assert os.stat(temporary).st_ino == os.fstat(descriptor).st_ino
    finally:
        os.close(descriptor)
        temporary.unlink(missing_ok=True)


def test_two_exports_never_share_a_temporary_name(tmp_path: Path) -> None:
    destination = tmp_path / "bundle.zip"

    names = {temporary_name(destination) for _ in range(50)}

    assert len(names) == 50
    assert all(name.parent == destination.parent for name in names)


def test_a_dangling_link_at_the_name_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "missing.bin"
    temporary = tmp_path / ".bundle.zip.0123456789abcdef.tmp"
    temporary.symlink_to(target)

    with pytest.raises(FileExistsError):
        open_temporary(temporary)
    assert not target.exists()
    assert temporary.is_symlink()


def test_a_link_to_a_file_at_the_name_is_refused(tmp_path: Path) -> None:
    victim = tmp_path / "victim.bin"
    victim.write_bytes(b"keep")
    temporary = tmp_path / ".bundle.zip.fedcba9876543210.tmp"
    temporary.symlink_to(victim)

    with pytest.raises(FileExistsError):
        open_temporary(temporary)
    assert victim.read_bytes() == b"keep"


def test_a_file_at_the_name_is_refused(tmp_path: Path) -> None:
    temporary = tmp_path / ".bundle.zip.aaaabbbbccccdddd.tmp"
    temporary.write_bytes(b"keep")

    with pytest.raises(FileExistsError):
        open_temporary(temporary)
    assert temporary.read_bytes() == b"keep"


def test_a_failed_write_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "bundle.zip"

    def broken(*_args: object, **_kwargs: object) -> object:
        raise OSError("no space left")

    monkeypatch.setattr("maxd.diagnostics.export.zipfile.ZipFile", broken)
    with pytest.raises(OSError, match="no space"):
        write_bundle(destination, [("manifest.json", b"{}")])
    assert not destination.exists()
    assert sorted(tmp_path.glob(".*.tmp")) == []
