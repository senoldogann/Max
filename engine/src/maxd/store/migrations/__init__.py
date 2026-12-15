"""Schema migrations: a frozen numbered list, then keyed modules (task 650).

``MIGRATIONS`` holds the 38 numbered migrations that were on main before task 650,
in their shipped order (``legacy_early`` and ``legacy_late``). The list is
closed: never edit, reorder or append to it.

Every newer migration is its own module here, ``m<YYYYMMDDHHMMSS>_<slug>.py``
(see ``keyed``), with the UTC time of writing in its name. A fresh database
runs them in id order after the numbered list. Each applied id is recorded in
the ``keyed_migrations`` table, so a migration that lands on ``main`` after a
newer one has shipped still runs, exactly once, on a database that already
has the newer one. Name the task in the module docstring; never rename or
delete a module once it has shipped.

``PRAGMA user_version`` keeps meaning the number of applied migrations:
``len(MIGRATIONS)`` plus the number of recorded keyed ids. ``known_count`` is
the number this build knows, which ``maxd --schema-version`` prints.
``store.db`` runs them.
"""

import sys

from maxd.store.migrations.keyed import KeyedMigration, discover
from maxd.store.migrations.legacy_early import EARLY
from maxd.store.migrations.legacy_late import LATE

#: The numbered list, closed at task 650.
MIGRATIONS: tuple[str, ...] = (*EARLY, *LATE)
#: How many numbered migrations shipped; keyed ones come after all of them.
NUMBERED_COUNT = 38
#: Every keyed migration in this package, in id order.
KEYED: tuple[KeyedMigration, ...] = discover(sys.modules[__name__])


def known_keyed() -> tuple[KeyedMigration, ...]:
    """The keyed migrations this build runs.

    Keyed migrations only ever follow the complete numbered list: a build
    whose numbered list is shorter predates task 650 and knows none. Tests
    that stand in for such a build shorten ``MIGRATIONS`` alone.
    """
    return KEYED if len(MIGRATIONS) >= NUMBERED_COUNT else ()


def known_count() -> int:
    """The ``user_version`` this build migrates a store to."""
    return len(MIGRATIONS) + len(known_keyed())


__all__ = ["KEYED", "MIGRATIONS", "NUMBERED_COUNT", "KeyedMigration", "known_count", "known_keyed"]
