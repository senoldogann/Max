import sqlite3

import pytest

from maxd.store import db


def test_a_failed_migration_rolls_back_both_schema_and_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with sqlite3.connect(":memory:") as connection:
        shipped = db.MIGRATIONS
        monkeypatch.setattr(
            db,
            "MIGRATIONS",
            (*shipped, "CREATE TABLE partial_example (id INT); INVALID SQL;"),
        )
        with pytest.raises(sqlite3.OperationalError, match="syntax error"):
            db.migrate(connection)
        assert connection.execute("PRAGMA user_version").fetchone() == (0,)
        assert (
            connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == []
        )
