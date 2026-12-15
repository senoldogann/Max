"""Which keyed migrations a store has applied, and which it still needs (task 650).

The ledger is one table of applied keyed-migration ids. ``user_version``
alone cannot say which keyed migrations ran: a migration that lands after a
newer one has shipped sorts before it, so a count would wrongly cover it.
The ledger is created with the first keyed migration a store applies, so a
store with none applied has exactly the pre-650 schema.
"""

import sqlite3
from collections.abc import Collection, Sequence
from dataclasses import dataclass

LEDGER_TABLE = "keyed_migrations"
LEDGER_SQL = (
    f"CREATE TABLE IF NOT EXISTS {LEDGER_TABLE} (id TEXT PRIMARY KEY NOT NULL) WITHOUT ROWID"
)


class LedgerMismatchError(RuntimeError):
    """``user_version`` and the ledger disagree; the store is not migrated."""


@dataclass(frozen=True, slots=True)
class KeyedPlan:
    """The keyed migrations still to run, in order, and applied ids this build lacks."""

    pending: tuple[str, ...]
    unknown: tuple[str, ...]


def applied_ids(connection: sqlite3.Connection) -> frozenset[str]:
    """The keyed migration ids the store records as applied."""
    exists = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (LEDGER_TABLE,)
    ).fetchone()
    if exists is None:
        return frozenset()
    rows: list[tuple[str]] = connection.execute(f"SELECT id FROM {LEDGER_TABLE}").fetchall()
    return frozenset(row[0] for row in rows)


def plan_keyed(
    stored: int, numbered: int, known: Sequence[str], applied: Collection[str]
) -> KeyedPlan:
    """What to run on a store at ``stored`` once its numbered migrations are done.

    ``known`` is this build's ids in order. The ledger must account for every
    version past the numbered list, and no keyed migration can have run before
    the numbered list finished; anything else is refused rather than guessed.
    """
    expected = max(stored - numbered, 0)
    if len(applied) != expected:
        raise LedgerMismatchError(
            f"user_version {stored} says {expected} keyed migrations ran, "
            f"the ledger records {len(applied)}; the store was not changed"
        )
    known_set = set(known)
    return KeyedPlan(
        pending=tuple(migration for migration in known if migration not in applied),
        unknown=tuple(sorted(set(applied) - known_set)),
    )


def record(connection: sqlite3.Connection, migration_id: str) -> None:
    """Mark ``migration_id`` applied, creating the ledger on first use."""
    connection.execute(LEDGER_SQL)
    connection.execute(f"INSERT INTO {LEDGER_TABLE} (id) VALUES (?)", (migration_id,))
