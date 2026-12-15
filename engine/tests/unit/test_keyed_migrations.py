"""Keyed migrations run once each, in id order, on top of the numbered list (task 650).

Found in the task 650 refactor: every branch that added a migration appended
to one numbered list and renumbered at merge. These tests pin what replaced
it: today's stores upgrade unchanged, a fresh store equals an upgraded one, a
migration that lands late runs exactly once, and an older engine still
refuses a store it does not know.
"""

import hashlib
import sqlite3
from collections.abc import Iterator

import pytest

from maxd.store import db, migrations
from maxd.store.migration_ledger import LEDGER_TABLE, LedgerMismatchError
from maxd.store.migrations import KeyedMigration
from support.schema_fixture import schema_dump

#: The numbered migrations as they stood when the list was closed (task 650).
SHIPPED_DIGEST = "9914bf2613ba05ac12ebe39ce5c8b9d344f1818aed784f2d81e190a2566c7cf2"
#: The closed numbered list.
N = migrations.NUMBERED_COUNT
#: How many numbered migrations the stable-20261214 engine knows.
STABLE_20261214 = 28

OLDER = KeyedMigration(
    id="m20261215040000_probe_notes",
    sql="CREATE TABLE probe_notes (id TEXT PRIMARY KEY NOT NULL);"
    " INSERT INTO probe_notes (id) VALUES ('ran');",
)
NEWER = KeyedMigration(
    id="m20261216090000_probe_flag",
    sql="ALTER TABLE conversations ADD COLUMN probe_flag INTEGER;",
)


def _version(connection: sqlite3.Connection) -> int:
    return int(connection.execute("PRAGMA user_version").fetchone()[0])


def _ledger(connection: sqlite3.Connection) -> list[str]:
    return [row[0] for row in connection.execute(f"SELECT id FROM {LEDGER_TABLE} ORDER BY id")]


@pytest.fixture
def connection() -> Iterator[sqlite3.Connection]:
    with sqlite3.connect(":memory:") as opened:
        yield opened


def _build(monkeypatch: pytest.MonkeyPatch, *keyed: KeyedMigration) -> None:
    monkeypatch.setattr(migrations, "KEYED", tuple(keyed))


def _today(connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    """A store as main and stable builds before task 650 leave it, with one chat."""
    with monkeypatch.context() as before:
        before.setattr(migrations, "KEYED", ())
        db.migrate(connection)
    with connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('c1', 'Kept', '2026-12-14')"
        )


def test_the_numbered_list_is_closed_and_unchanged() -> None:
    assert len(migrations.MIGRATIONS) == migrations.NUMBERED_COUNT == N == 37
    digest = hashlib.sha256("\x00".join(migrations.MIGRATIONS).encode()).hexdigest()
    assert digest == SHIPPED_DIGEST


def test_without_keyed_migrations_the_store_is_exactly_todays(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _build(monkeypatch)
    db.migrate(connection)
    assert _version(connection) == migrations.known_count() == N
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    assert LEDGER_TABLE not in tables


def test_a_store_at_todays_version_upgrades_cleanly(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _today(connection, monkeypatch)
    _build(monkeypatch, OLDER, NEWER)
    db.migrate(connection)
    assert _version(connection) == N + 2 == migrations.known_count()
    assert _ledger(connection) == [OLDER.id, NEWER.id]
    assert connection.execute("SELECT id, title, probe_flag FROM conversations").fetchall() == [
        ("c1", "Kept", None)
    ]
    assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    db.migrate(connection)
    assert connection.execute("SELECT COUNT(*) FROM probe_notes").fetchone() == (1,)


@pytest.mark.parametrize("start", [STABLE_20261214, N])
def test_a_fresh_store_equals_an_upgraded_one(monkeypatch: pytest.MonkeyPatch, start: int) -> None:
    _build(monkeypatch, OLDER, NEWER)
    with sqlite3.connect(":memory:") as fresh, sqlite3.connect(":memory:") as upgraded:
        db.migrate(fresh)
        with monkeypatch.context() as older:
            older.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:start])
            older.setattr(migrations, "KEYED", ())
            db.migrate(upgraded)
            assert _version(upgraded) == start
        db.migrate(upgraded)
        assert _version(upgraded) == _version(fresh) == N + 2
        assert _ledger(upgraded) == _ledger(fresh)
        assert schema_dump(upgraded) == schema_dump(fresh)


def test_a_migration_that_lands_late_runs_exactly_once(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NEWER shipped first; OLDER, written earlier, reached main afterwards."""
    _today(connection, monkeypatch)
    _build(monkeypatch, NEWER)
    db.migrate(connection)
    assert (_version(connection), _ledger(connection)) == (N + 1, [NEWER.id])

    _build(monkeypatch, OLDER, NEWER)
    db.migrate(connection)
    db.migrate(connection)
    assert _version(connection) == N + 2 == migrations.known_count()
    assert _ledger(connection) == [OLDER.id, NEWER.id]
    assert connection.execute("SELECT id FROM probe_notes").fetchall() == [("ran",)]
    with sqlite3.connect(":memory:") as fresh:
        db.migrate(fresh)
        assert schema_dump(fresh) == schema_dump(connection)


def test_a_failed_keyed_migration_rolls_back_schema_version_and_ledger(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _today(connection, monkeypatch)
    broken = KeyedMigration(id="m20261217000000_broken", sql="CREATE TABLE x (id INT); NOPE;")
    _build(monkeypatch, OLDER, broken)
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(connection)
    assert _version(connection) == N
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master")}
    assert {"x", "probe_notes", LEDGER_TABLE}.isdisjoint(tables)


def test_a_backfill_runs_once_in_the_same_transaction(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def backfill(opened: sqlite3.Connection) -> None:
        calls.append(_version(opened))
        opened.execute("UPDATE conversations SET probe_flag = 1")

    _today(connection, monkeypatch)
    _build(monkeypatch, KeyedMigration(id=NEWER.id, sql=NEWER.sql, backfill=backfill))
    db.migrate(connection)
    db.migrate(connection)
    assert calls == [N]
    assert connection.execute("SELECT probe_flag FROM conversations").fetchall() == [(1,)]


def test_an_engine_older_than_the_keyed_migrations_refuses_the_store(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _build(monkeypatch, OLDER, NEWER)
    db.migrate(connection)
    before = schema_dump(connection)
    for numbered, keyed in [(N, ()), (STABLE_20261214, ()), (N, (OLDER,))]:
        with monkeypatch.context() as older:
            older.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:numbered])
            older.setattr(migrations, "KEYED", keyed)
            with pytest.raises(db.NewerDatabaseError) as raised:
                db.migrate(connection)
        assert raised.value.stored_version == N + 2
        assert raised.value.known_version == numbered + len(keyed)
    assert _version(connection) == N + 2
    assert schema_dump(connection) == before


def test_the_installer_count_check_refuses_whatever_the_engine_cannot_know(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Mac guard refuses when ``maxd --schema-version`` < ``user_version``.

    ``user_version`` counts applied migrations, so a build that knows fewer
    cannot know them all. A build on main's line knows a superset of every
    earlier build's ids, so it is never refused wrongly.
    """
    _build(monkeypatch, OLDER, NEWER)
    db.migrate(connection)
    stored = _version(connection)
    for keyed, allowed in [((), False), ((OLDER,), False), ((OLDER, NEWER), True)]:
        monkeypatch.setattr(migrations, "KEYED", keyed)
        assert (migrations.known_count() >= stored) is allowed


def test_a_store_with_a_keyed_id_this_build_lacks_is_refused_even_at_the_same_count(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A build from an unmerged branch left a migration main never got."""
    _today(connection, monkeypatch)
    _build(monkeypatch, NEWER)
    db.migrate(connection)
    _build(monkeypatch, OLDER)
    before = schema_dump(connection)
    with pytest.raises(db.NewerDatabaseError) as raised:
        db.migrate(connection)
    assert raised.value.unknown_ids == (NEWER.id,)
    assert NEWER.id in str(raised.value)
    assert (_version(connection), schema_dump(connection)) == (N + 1, before)


def test_a_ledger_that_disagrees_with_user_version_is_refused_untouched(
    connection: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _today(connection, monkeypatch)
    _build(monkeypatch, OLDER, NEWER)
    db.migrate(connection)
    connection.execute(f"DELETE FROM {LEDGER_TABLE} WHERE id = ?", (NEWER.id,))
    connection.commit()
    with pytest.raises(LedgerMismatchError):
        db.migrate(connection)
    assert _version(connection) == N + 2
    assert _ledger(connection) == [OLDER.id]
