"""A report screenshot is written and synced before the store's writer lock (task 204)."""

import os
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from maxd.problem_reports import ReportBody, ReportSubmission
from maxd.store import DeviceTokenStore
from maxd.store.db import initialize_database
from maxd.store.report_files import ABANDONED_STAGE_SECONDS
from maxd.store.reports import ReportStore


def _report() -> ReportSubmission:
    body = ReportBody(
        id=uuid4(),
        created_at=datetime.now(UTC),
        note="A note",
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
    return ReportSubmission(body, "b" * 64, b"\xff\xd8\xff" + b"x" * 1024)


def _store(path: Path) -> tuple[ReportStore, int]:
    store = ReportStore(path / "maxd.sqlite3", path / "reports")
    initialize_database(store.database_path)
    tokens = DeviceTokenStore(store.database_path)
    device_id = tokens.device_id(tokens.create_device_token("test"))
    assert device_id is not None
    return store, device_id


def _writer_lock_free(database: Path) -> bool:
    """Whether another writer could take BEGIN IMMEDIATE right now, without waiting."""
    with closing(sqlite3.connect(database, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            return False
        db.rollback()
        return True


def test_the_screenshot_fsync_happens_before_the_writer_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, device_id = _store(tmp_path)
    fsync = os.fsync
    free_at_fsync: list[bool] = []

    def spy(descriptor: int) -> None:
        free_at_fsync.append(_writer_lock_free(store.database_path))
        fsync(descriptor)

    monkeypatch.setattr("maxd.store.report_files.os.fsync", spy)
    report = _report()
    assert store.submit(report, device_id, datetime.now(UTC)) == "created"
    assert free_at_fsync == [True]
    assert store.screenshot_path(report.body.id).read_bytes() == report.screenshot


def test_only_an_old_staged_file_counts_as_abandoned(tmp_path: Path) -> None:
    """A fresh staged file may be another writer's, waiting for the lock."""
    store, device_id = _store(tmp_path)
    store.screenshots.mkdir(mode=0o700)
    fresh = store.screenshots / ".report-fresh.tmp"
    stale = store.screenshots / ".report-stale.tmp"
    _ = fresh.write_bytes(b"staged")
    _ = stale.write_bytes(b"crashed")
    old = time.time() - ABANDONED_STAGE_SECONDS - 60
    os.utime(stale, (old, old))

    assert store.submit(_report(), device_id, datetime.now(UTC)) == "created"

    assert fresh.exists()
    assert not stale.exists()
