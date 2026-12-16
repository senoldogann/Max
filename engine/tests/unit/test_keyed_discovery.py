"""Keyed migration modules are found, validated and ordered by id (task 650).

Found in the task 650 refactor: the order of new migrations must come from
their file names alone, so two branches never edit the same lines.
"""

import importlib
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from maxd.store import migrations
from maxd.store.migrations import keyed
from maxd.store.migrations.keyed import KeyedMigration, KeyedMigrationError


def _package(root: Path, name: str, modules: dict[str, str]) -> Path:
    package = root / name
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    for module, body in modules.items():
        (package / f"{module}.py").write_text(body, encoding="utf-8")
    return package


def test_modules_are_discovered_in_id_order_with_their_sql_and_backfill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _package(
        tmp_path,
        "keyed_probe_order",
        {
            "m20270102000000_second": 'SQL = "CREATE TABLE b (id INT)"\n',
            "m20261231235959_first": (
                'SQL = "CREATE TABLE a (id INT)"\n\ndef backfill(connection):\n    pass\n'
            ),
            "helpers": "VALUE = 1\n",
        },
    )
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    found = keyed.discover(importlib.import_module("keyed_probe_order"))
    assert [migration.id for migration in found] == [
        "m20261231235959_first",
        "m20270102000000_second",
    ]
    assert found[0].backfill is not None
    assert found[1].backfill is None
    assert found[1].sql == "CREATE TABLE b (id INT)"


@pytest.mark.parametrize(
    ("module", "body"),
    [
        ("m2026121504_short_stamp", 'SQL = "SELECT 1"\n'),
        ("m20261315000000_bad_month", 'SQL = "SELECT 1"\n'),
        ("m20261215040000_Upper", 'SQL = "SELECT 1"\n'),
        ("m20261215040000_no_sql", "OTHER = 1\n"),
        ("m20261215040000_blank", 'SQL = "  "\n'),
        ("m20261215040000_bad_hook", 'SQL = "SELECT 1"\nbackfill = 3\n'),
    ],
)
def test_a_module_that_looks_keyed_but_is_not_valid_fails_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module: str, body: str
) -> None:
    name = f"keyed_probe_bad_{module.lower()}"
    _package(tmp_path, name, {module: body})
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    with pytest.raises(KeyedMigrationError):
        keyed.discover(importlib.import_module(name))


def test_two_ids_may_not_share_a_timestamp() -> None:
    with pytest.raises(KeyedMigrationError, match="share a timestamp"):
        keyed.ordered(
            [
                KeyedMigration(id="m20261215040000_a", sql="SELECT 1"),
                KeyedMigration(id="m20261215040000_b", sql="SELECT 1"),
            ]
        )


def test_the_shipped_keyed_migrations_are_valid_and_not_dated_in_the_future() -> None:
    """A future stamp would sort after migrations written later than it."""
    assert keyed.ordered(migrations.KEYED) == migrations.KEYED
    now = datetime.now(UTC)
    for migration in migrations.KEYED:
        assert keyed.migration_time(migration.id) <= now


def test_a_build_with_a_short_numbered_list_knows_no_keyed_migrations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = KeyedMigration(id="m20261215040000_probe", sql="SELECT 1")
    monkeypatch.setattr(migrations, "KEYED", (probe,))
    assert migrations.known_keyed() == (probe,)
    assert migrations.known_count() == migrations.NUMBERED_COUNT + 1
    monkeypatch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:28])
    assert migrations.known_keyed() == ()
    assert migrations.known_count() == 28
