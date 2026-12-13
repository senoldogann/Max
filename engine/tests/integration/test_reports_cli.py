"""A stopped engine's problem reports are editable only through the local CLI."""

import base64
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from maxd.problem_reports import ReportBody, ReportSubmission
from maxd.report_cli import run
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.db import connect, connect_read_only, initialize_database
from maxd.store.migrations import MIGRATIONS
from maxd.store.reports import ReportCapacity, ReportRateLimited, ReportStore


def _report() -> ReportSubmission:
    body = ReportBody(
        id=uuid4(),
        created_at=datetime.now(UTC),
        note="Keep this note private",
        platform="macos",
        app_version="0.1.0",
        app_build="17",
        os_version="26.0",
        device_model="Mac",
        api_version=2,
        connection="offline",
        screen="chat",
        events=[],
        previous_session_events=[],
    )
    return ReportSubmission(body, "a" * 64, b"\xff\xd8\xffimage")


def _store(path: Path) -> tuple[ReportStore, int]:
    store = ReportStore(path / "maxd.sqlite3", path / "reports")
    initialize_database(store.database_path)
    tokens = DeviceTokenStore(store.database_path)
    device_id = tokens.device_id(tokens.create_device_token("test"))
    assert device_id is not None
    return store, device_id


def _cli(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = Path(sys.executable).with_name("maxd-reports")
    return subprocess.run(
        (str(script), *args),
        env=os.environ | {"MAX_DATA_DIR": str(path)},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )


def test_closed_or_reopened_report_does_not_restore_screenshot_on_replay(tmp_path: Path) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    key = report.body.id
    now = datetime.now(UTC)
    assert store.submit(report, device_id, now) == "created"
    assert str(key) in _cli(tmp_path, "list", "--status", "open").stdout
    shown = _cli(tmp_path, "show", str(key)).stdout
    assert "Keep this note private" in shown and str(store.screenshot_path(key)) in shown
    assert base64.b64encode(report.screenshot or b"").decode() not in shown
    assert _cli(tmp_path, "close", str(key), "--by", "fixed in #1").returncode == 0
    assert not store.screenshot_path(key).exists()
    assert "fixed in #1" in _cli(tmp_path, "show", str(key)).stdout
    assert str(key) in _cli(tmp_path, "list", "--status", "closed").stdout
    assert store.submit(report, device_id, now) == "replayed"
    assert not store.screenshot_path(key).exists()
    _cli(tmp_path, "reopen", str(key))
    assert str(key) in _cli(tmp_path, "list", "--status", "open").stdout
    assert store.submit(report, device_id, now) == "replayed"
    assert not store.screenshot_path(key).exists()
    _cli(tmp_path, "delete", str(key))
    assert store.show(key) is None


def test_replay_recovers_where_insert_or_file_rename_was_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    key = report.body.id
    now = datetime.now(UTC)
    file = store.screenshot_path(key)

    def interrupted(staged: Path | None, target: Path) -> None:
        assert staged is not None and staged.exists() and target == file
        raise OSError("fixture: crashed before rename")

    with monkeypatch.context() as patch:
        patch.setattr("maxd.store.reports.publish_screenshot", interrupted)
        with pytest.raises(OSError, match="fixture"):
            store.submit(report, device_id, now)
    assert store.show(key) is None and not file.exists()
    assert list(store.screenshots.iterdir()) == []
    assert store.submit(report, device_id, now) == "created"
    file.unlink()
    assert store.submit(report, device_id, now) == "replayed"
    assert file.read_bytes() == report.screenshot


def test_limits_survive_restart_and_deleting_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, device_id = _store(tmp_path)
    now = datetime.now(UTC)
    first, second = _report(), _report()
    monkeypatch.setattr("maxd.store.reports.MAX_PER_HOUR", 1)
    assert store.submit(first, device_id, now) == "created"
    assert store.delete(first.body.id)
    bounced = ReportStore(store.database_path, store.screenshots)
    with pytest.raises(ReportRateLimited):
        bounced.admit(second.body.id, device_id, now + timedelta(minutes=59))
    bounced.admit(second.body.id, device_id, now + timedelta(hours=1))


def test_reopen_does_not_cross_capacity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store, device_id = _store(tmp_path)
    now = datetime.now(UTC)
    monkeypatch.setattr("maxd.store.reports.MAX_OPEN", 1)
    a, b = _report(), _report()
    assert store.submit(a, device_id, now) == "created"
    assert store.close(a.body.id, "fixed", now)
    assert store.submit(b, device_id, now) == "created"
    with pytest.raises(ReportCapacity):
        store.reopen(a.body.id)


def test_reports_migrate_from_v8_without_touching_existing_titles(tmp_path: Path) -> None:
    path = tmp_path / "maxd.sqlite3"
    with closing(connect(path)) as db, db:
        for step in MIGRATIONS[:8]:
            db.executescript(step)
        db.execute("PRAGMA user_version=8")
        db.execute(
            "INSERT INTO conversations (id, title, created_at, title_kind) VALUES (?, ?, ?, ?)",
            (uuid4().hex, "Generate ideas", "2026-12-10T00:00:00Z", "ideas"),
        )
    initialize_database(path)
    initialize_database(path)
    with closing(connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (len(MIGRATIONS),)
        assert db.execute("SELECT id FROM problem_reports").fetchall() == []
        assert db.execute("SELECT title, title_kind FROM conversations").fetchall() == [
            ("Generate ideas", "ideas")
        ]
        for stmt in (
            "INSERT INTO problem_reports VALUES (?, 'bad', '{}', 1, '1', 'time', 'hash',"
            " 'open', NULL, NULL, 0, 0)",
            "INSERT INTO problem_reports VALUES (?, 'ios', '{}', 1, '1', 'time', 'hash',"
            " 'bad', NULL, NULL, 0, 0)",
        ):
            with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
                db.execute(stmt, (str(UUID(int=4)),))


def test_delete_removes_an_open_report_screenshot(tmp_path: Path) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    assert store.submit(report, device_id, datetime.now(UTC)) == "created"
    _cli(tmp_path, "delete", str(report.body.id))
    assert not store.screenshot_path(report.body.id).exists()


def _failed_cli(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    with pytest.raises(subprocess.CalledProcessError) as failed:
        _cli(path, *args)
    error = failed.value
    return subprocess.CompletedProcess(error.cmd, error.returncode, error.stdout, error.stderr)


def test_export_of_an_unknown_report_says_not_found(tmp_path: Path) -> None:
    _store(tmp_path)
    out = tmp_path / "bundle.zip"
    result = _failed_cli(tmp_path, "export", str(uuid4()), "--out", str(out))
    assert result.returncode == 1
    assert "Problem report not found." in result.stderr
    assert not out.exists()


def test_export_names_the_out_file_when_it_cannot_be_written(tmp_path: Path) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    parent = tmp_path / "read-only"
    parent.mkdir()
    parent.chmod(0o500)
    out = parent / "bundle.zip"
    assert store.submit(report, device_id, datetime.now(UTC)) == "created"
    try:
        result = _failed_cli(tmp_path, "export", str(report.body.id), "--out", str(out))
    finally:
        parent.chmod(0o700)
    assert result.returncode == 1
    assert f"Could not write {out}" in result.stderr
    assert str(store.database_path) not in result.stderr


def test_export_refuses_a_file_that_exists(tmp_path: Path) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    out = tmp_path / "bundle.zip"
    out.write_bytes(b"keep")
    assert store.submit(report, device_id, datetime.now(UTC)) == "created"
    result = _failed_cli(tmp_path, "export", str(report.body.id), "--out", str(out))
    assert result.returncode == 1
    assert f"{out} already exists" in result.stderr
    assert out.read_bytes() == b"keep"


def test_the_export_reads_the_database_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    assert store.submit(report, device_id, datetime.now(UTC)) == "created"
    out = tmp_path / "bundle.zip"
    settings = Settings.from_env(
        {"MAX_DATA_DIR": str(tmp_path), "MAX_LOG_DIR": str(tmp_path / "logs")}
    )

    def denied(_path: Path) -> None:
        raise AssertionError("the export opened the store for writing")

    monkeypatch.setattr("maxd.store.reports.connect_existing", denied)
    assert run(["export", str(report.body.id), "--out", str(out)], settings) == 0
    assert out.is_file()


def test_a_report_this_engine_cannot_read_exits_1_with_one_line(tmp_path: Path) -> None:
    store, _device_id = _store(tmp_path)
    key = uuid4()
    with closing(connect(store.database_path)) as db, db:
        db.execute(
            "INSERT INTO problem_reports (id, platform, body_json, device_id, engine_version,"
            " received_at, body_sha256, status, screenshot_bytes, has_screenshot)"
            " VALUES (?, 'ios', ?, 1, '1', '2026-12-12T10:00:00+00:00', ?, 'open', 0, 0)",
            (str(key), '{"from_a_newer_engine": 1}', "0" * 64),
        )
    out = tmp_path / "bundle.zip"

    result = _failed_cli(tmp_path, "export", str(key), "--out", str(out))

    assert result.returncode == 1
    assert str(key) in result.stderr
    assert len(result.stderr.strip().splitlines()) == 1
    assert not out.exists()


def test_the_read_only_connection_cannot_write(tmp_path: Path) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    assert store.submit(report, device_id, datetime.now(UTC)) == "created"

    with (
        closing(connect_read_only(store.database_path)) as db,
        pytest.raises(sqlite3.OperationalError, match="readonly"),
    ):
        db.execute("DELETE FROM problem_reports")


def test_cli_does_not_create_or_migrate_a_database(tmp_path: Path) -> None:
    missing = tmp_path / "mistyped"
    result = _failed_cli(missing, "list")
    assert result.returncode == 1
    assert str(missing / "maxd.sqlite3") in result.stderr
    assert not missing.exists()
    path = tmp_path / "maxd.sqlite3"
    with closing(connect(path)) as db, db:
        for step in MIGRATIONS[:8]:
            db.executescript(step)
        db.execute("PRAGMA user_version=8")
    result = _failed_cli(tmp_path, "list")
    assert result.returncode == 1
    assert "no such table: problem_reports" in result.stderr
    with closing(connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (8,)


def test_cli_preserves_storage_error_type_message_and_path(tmp_path: Path) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    assert store.submit(report, device_id, datetime.now(UTC)) == "created"
    # WAL readers are not blocked by an exclusive lock, so the storage
    # error is provoked with a write; it waits out the busy timeout.
    with closing(connect(store.database_path)) as db, db:
        db.execute("BEGIN EXCLUSIVE")
        result = _failed_cli(tmp_path, "close", str(report.body.id), "--by", "fixed")
    assert result.returncode == 1
    assert str(store.database_path) in result.stderr
    assert "OperationalError: database is locked" in result.stderr


@pytest.mark.parametrize("action", ["close", "delete"])
def test_failed_unlink_never_rolls_back_the_database_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, action: str
) -> None:
    store, device_id = _store(tmp_path)
    report = _report()
    key, now = report.body.id, datetime.now(UTC)
    image = store.screenshot_path(key)
    assert store.submit(report, device_id, now) == "created"

    def denied(_path: Path, **_kwargs: bool) -> None:
        raise PermissionError("fixture: unlink failed")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", denied)
        with pytest.raises(PermissionError, match="fixture"):
            if action == "close":
                store.close(key, "fixed", now)
            else:
                store.delete(key)
    row = store.show(key)
    if action == "close":
        assert row is not None and row.status == "closed" and not row.has_screenshot
    else:
        assert row is None
    assert image.is_file()


def test_delayed_delete_cleanup_keeps_newly_committed_screenshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, device_id = _store(tmp_path)
    first = _report()
    key, now = first.body.id, datetime.now(UTC)
    second = ReportSubmission(first.body, "b" * 64, b"\xff\xd8\xffreplacement")
    assert store.submit(first, device_id, now) == "created"
    finish = ReportStore._remove_unreferenced_screenshot  # pyright: ignore[reportPrivateUsage]

    def replace_before_cleanup(self: ReportStore, key: UUID) -> None:
        assert self.submit(second, device_id, now) == "created"
        finish(self, key)

    monkeypatch.setattr(ReportStore, "_remove_unreferenced_screenshot", replace_before_cleanup)
    assert store.delete(key)
    assert store.screenshot_path(key).read_bytes() == second.screenshot


def test_cli_capacity_error_includes_current_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    store, device_id = _store(tmp_path)
    now = datetime.now(UTC)
    monkeypatch.setattr("maxd.store.reports.MAX_OPEN", 1)
    first, second = _report(), _report()
    assert store.submit(first, device_id, now) == "created"
    assert store.close(first.body.id, "fixed", now)
    assert store.submit(second, device_id, now) == "created"
    assert run(["reopen", str(first.body.id)], Settings(data_dir=tmp_path)) == 1
    error = capsys.readouterr().err
    assert "1 open reports" in error and "8 screenshot bytes" in error
