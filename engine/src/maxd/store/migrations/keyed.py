"""Keyed migrations: one module per migration, ordered by its id (task 650).

A keyed migration is a module in ``maxd.store.migrations`` named
``m<YYYYMMDDHHMMSS>_<slug>``: the UTC time its author created it, then a
lowercase slug. The module name is the migration's id. It defines ``SQL``
(one or more complete statements) and may define ``backfill(connection)``,
which runs right after the SQL in the same transaction.

Ids sort by time because the timestamp has a fixed width, so the order is
fixed by the file names alone and two branches never edit the same lines.
"""

import importlib
import pkgutil
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from types import ModuleType

Backfill = Callable[[sqlite3.Connection], None]

#: A keyed migration's module name, which is also its id.
KEYED_NAME = re.compile(r"m(?P<stamp>\d{14})_[a-z0-9]+(?:_[a-z0-9]+)*")
#: A module name that starts like a keyed migration; it must then be one.
_LOOKS_KEYED = re.compile(r"m\d")
_STAMP_FORMAT = "%Y%m%d%H%M%S"


class KeyedMigrationError(ValueError):
    """A module in the migrations package is not a valid keyed migration."""


@dataclass(frozen=True, slots=True)
class KeyedMigration:
    """One keyed migration: its id, its SQL and its optional Python step."""

    id: str
    sql: str
    backfill: Backfill | None = None


def is_keyed_name(name: str) -> bool:
    """Whether ``name`` claims to be a keyed migration module."""
    return _LOOKS_KEYED.match(name) is not None


def migration_time(migration_id: str) -> datetime:
    """The UTC creation time a valid id carries; raises on a malformed id."""
    match = KEYED_NAME.fullmatch(migration_id)
    if match is None:
        raise KeyedMigrationError(
            f"{migration_id!r} is not a keyed migration name: m<YYYYMMDDHHMMSS>_<slug>"
        )
    try:
        stamp = datetime.strptime(match["stamp"], _STAMP_FORMAT)
    except ValueError as error:
        raise KeyedMigrationError(f"{migration_id!r} has an impossible timestamp") from error
    return stamp.replace(tzinfo=UTC)


def ordered(migrations: Iterable[KeyedMigration]) -> tuple[KeyedMigration, ...]:
    """Validate every id and return the migrations in id order."""
    result = tuple(sorted(migrations, key=lambda migration: migration.id))
    for migration in result:
        _ = migration_time(migration.id)
        if not migration.sql.strip():
            raise KeyedMigrationError(f"{migration.id} has no SQL")
    # Two ids may never share a timestamp: the order between them would
    # then hang on the slug, which says nothing about when they were written.
    stamps = [migration.id[: len("m") + 14] for migration in result]
    if len(set(stamps)) != len(stamps):
        raise KeyedMigrationError("two keyed migrations share a timestamp")
    return result


def _from_module(name: str, module: ModuleType) -> KeyedMigration:
    sql: object = getattr(module, "SQL", None)
    if not isinstance(sql, str):
        raise KeyedMigrationError(f"{name} defines no SQL string")
    backfill: object = getattr(module, "backfill", None)
    if backfill is not None and not callable(backfill):
        raise KeyedMigrationError(f"{name}.backfill is not callable")
    return KeyedMigration(id=name, sql=sql, backfill=backfill)  # pyright: ignore[reportArgumentType]


def discover(package: ModuleType) -> tuple[KeyedMigration, ...]:
    """Import every keyed module in ``package`` and return them in id order."""
    found: list[KeyedMigration] = []
    for info in pkgutil.iter_modules(package.__path__):
        if not is_keyed_name(info.name):
            continue
        _ = migration_time(info.name)
        module = importlib.import_module(f"{package.__name__}.{info.name}")
        found.append(_from_module(info.name, module))
    return ordered(found)
