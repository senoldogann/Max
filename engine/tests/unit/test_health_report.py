"""The local health report compares completed runs without exposing their content."""

import json
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from maxd.claude_updates import ClaudeUpdateStatus
from maxd.main import main
from maxd.store.db import connect, initialize_database

NOW = datetime(2026, 12, 15, 5, 0, tzinfo=UTC)
FLAG = "--health-report"


def test_report_compares_disjoint_windows_and_keeps_only_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MAX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("maxd.health_report._now", lambda: NOW)

    async def versions() -> ClaudeUpdateStatus:
        return ClaudeUpdateStatus(None, "2.1.2", None, installed_error="cli_failed")

    monkeypatch.setattr("maxd.health_report.check_claude_updates", versions)
    db = tmp_path / "maxd.sqlite3"
    initialize_database(db)
    with closing(connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
            ("private-id", "private-title", NOW.isoformat()),
        )
        conn.executemany(
            """INSERT INTO runs (id, conversation_id, status, created_at, finished_at)
               VALUES (?, 'private-id', ?, ?, ?)""",
            [
                (str(index), status, NOW.isoformat(), at.isoformat() if at else None)
                for index, (status, at) in enumerate(
                    [
                        ("error", NOW - timedelta(days=2)),
                        ("error", NOW - timedelta(days=1, microseconds=1)),
                        ("done", NOW - timedelta(days=1)),
                        ("error", NOW - timedelta(microseconds=1)),
                        ("done", NOW),
                        ("error", NOW - timedelta(days=2, microseconds=1)),
                        ("queued", None),
                        ("running", None),
                    ]
                )
            ],
        )
    before = db.read_bytes()
    main([FLAG])

    output = capsys.readouterr().out
    report = cast(dict[str, object], json.loads(output))
    assert report == {
        "as_of": NOW.isoformat(),
        "last_24_hours": {"done": 1, "error": 1},
        "previous_24_hours": {"done": 0, "error": 2},
        "queued": 1,
        "running": 1,
        "claude_code": {
            "installed": None,
            "latest": "2.1.2",
            "update_available": None,
            "installed_error": "cli_failed",
            "latest_error": None,
        },
        "repair_proposals": [
            {
                "check": "claude_installed_version",
                "proposal": "inspect_cli_version",
                "reason": "The executable exited unsuccessfully while checking its version.",
                "owner_step": (
                    "In Terminal on the Mac, run the configured Claude executable with --version. "
                    "Read the error shown there before deciding what to change."
                ),
            }
        ],
    }
    assert db.read_bytes() == before
    assert not (tmp_path / "logs").exists()


def test_missing_store_is_an_error_and_does_not_create_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "not-installed"
    monkeypatch.setenv("MAX_DATA_DIR", str(missing))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))
    with pytest.raises(SystemExit) as failure:
        main([FLAG])
    assert failure.value.code == 1
    assert "database" in capsys.readouterr().err
    assert not missing.exists()
    assert not (tmp_path / "logs").exists()


def test_corrupt_store_is_reported_without_echoing_its_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "private-path"
    data_dir.mkdir()
    contents = b"private-data, not a SQLite database"
    db = data_dir / "maxd.sqlite3"
    db.write_bytes(contents)
    monkeypatch.setenv("MAX_DATA_DIR", str(data_dir))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))
    with pytest.raises(SystemExit) as failure:
        main([FLAG])
    captured = capsys.readouterr()
    assert failure.value.code == 1
    assert "SQLITE_NOTADB" in captured.err
    assert "private" not in captured.err
    assert captured.out == ""
    assert db.read_bytes() == contents
    assert not (tmp_path / "logs").exists()
