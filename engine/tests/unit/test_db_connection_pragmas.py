"""Every SQLite connection zeroes deleted content (task 637).

Found auditing the erase paths: no connection set ``secure_delete``, so
whether a deleted row was overwritten or merely unlinked depended on
the SQLite build's compile-time default. The value assertions alone
cannot catch that on a build that defaults it on, so one test records
the statements each connection factory issues.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import cast

import pytest

from maxd.messages.store import ChatDatabase
from maxd.store import db
from support.messages_db import ChatDb


def _pragma(connection: sqlite3.Connection, name: str) -> int:
    return int(connection.execute(f"PRAGMA {name}").fetchone()[0])


@pytest.fixture
def chat_db(tmp_path: Path) -> Iterator[ChatDb]:
    database = ChatDb(tmp_path / "chat.db")
    yield database
    database.close()


def test_store_connections_zero_deleted_content(tmp_path: Path) -> None:
    database_path = tmp_path / "maxd.sqlite3"
    db.initialize_database(database_path)
    for factory in (db.connect, db.connect_existing):
        with closing(factory(database_path)) as connection:
            assert _pragma(connection, "secure_delete") == 1
            assert _pragma(connection, "foreign_keys") == 1


def test_messages_connection_zeroes_deleted_content(chat_db: ChatDb) -> None:
    connection = ChatDatabase(chat_db.path, chat_db.path)._connect()  # pyright: ignore[reportPrivateUsage]
    with closing(connection):
        assert _pragma(connection, "secure_delete") == 1


def test_every_connection_factory_issues_the_secure_delete_pragma(
    tmp_path: Path,
    chat_db: ChatDb,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_path = tmp_path / "maxd.sqlite3"
    db.initialize_database(database_path)
    issued: list[str] = []
    real_connect = sqlite3.connect

    def recording_connect(*args: object, **kwargs: object) -> sqlite3.Connection:
        connection = cast(sqlite3.Connection, real_connect(*args, **kwargs))  # type: ignore[arg-type]
        connection.set_trace_callback(issued.append)
        return connection

    monkeypatch.setattr(sqlite3, "connect", recording_connect)
    with closing(db.connect(tmp_path / "fresh.sqlite3")):
        assert "PRAGMA secure_delete = ON" in issued
    issued.clear()
    with closing(db.connect_existing(database_path)):
        assert "PRAGMA secure_delete = ON" in issued
    issued.clear()
    messages = ChatDatabase(chat_db.path, chat_db.path)
    with closing(messages._connect()):  # pyright: ignore[reportPrivateUsage]
        assert "PRAGMA secure_delete = ON" in issued
