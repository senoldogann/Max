"""A store written by a newer maxd is refused untouched, never run on."""

import json
import sqlite3
from pathlib import Path

import pytest

from maxd.main import main
from maxd.store import db, migrations


def _version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def test_a_newer_database_refuses_to_migrate_and_stays_untouched() -> None:
    with sqlite3.connect(":memory:") as connection:
        newer = len(migrations.MIGRATIONS) + 1
        connection.execute(f"PRAGMA user_version = {newer}")
        with pytest.raises(db.NewerDatabaseError) as raised:
            db.migrate(connection)
        assert raised.value.stored_version == newer
        assert raised.value.known_version == len(migrations.MIGRATIONS)
        assert str(newer) in str(raised.value)
        assert _version(connection) == newer
        tables = connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        assert tables == []


def test_a_current_database_migrates_as_a_no_op() -> None:
    with sqlite3.connect(":memory:") as connection:
        db.migrate(connection)
        assert _version(connection) == len(migrations.MIGRATIONS)
        db.migrate(connection)
        assert _version(connection) == len(migrations.MIGRATIONS)


def test_an_older_database_still_migrates_forward(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with sqlite3.connect(":memory:") as connection:
        shipped = migrations.MIGRATIONS
        monkeypatch.setattr(migrations, "MIGRATIONS", shipped[:-1])
        db.migrate(connection)
        assert _version(connection) == len(shipped) - 1
        monkeypatch.setattr(migrations, "MIGRATIONS", shipped)
        db.migrate(connection)
        assert _version(connection) == len(shipped)


def test_startup_exits_non_zero_on_a_newer_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    database_path = tmp_path / "maxd.sqlite3"
    newer = len(migrations.MIGRATIONS) + 1
    with sqlite3.connect(database_path) as connection:
        connection.execute(f"PRAGMA user_version = {newer}")
    monkeypatch.setenv("MAX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MAX_LOG_DIR", str(tmp_path / "logs"))
    with pytest.raises(SystemExit) as raised:
        main()
    assert raised.value.code == 1
    lines = [
        json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")
    ]
    errors = [line for line in lines if line["level"] == "error"]
    assert [line["message"] for line in errors] == ["database_newer_than_maxd"]
    assert errors[0]["stored_version"] == newer
    assert errors[0]["known_version"] == len(migrations.MIGRATIONS)
    with sqlite3.connect(database_path) as connection:
        assert _version(connection) == newer
