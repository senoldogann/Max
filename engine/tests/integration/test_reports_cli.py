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
from maxd.store import DeviceTokenStore
from maxd.store.db import MIGRATIONS, connect, initialize_database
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
    store.initialize()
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
        assert db.execute("PRAGMA user_version").fetchone() == (9,)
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
