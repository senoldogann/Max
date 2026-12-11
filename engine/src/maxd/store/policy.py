"""The permission policy store: seven category choices and one revision.

Nothing reads this policy to gate a run yet; this slice only stores it and
lets a paired device tighten it (see ``docs/permissions.md``). A stored
value outside the validated sets fails closed: reads report it as
``invalid`` with an effective Block, never as Allow.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from maxd.schedules.models import ApprovalMode
from maxd.store.db import connect, initialize_database

type CategoryId = Literal[
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
]
type Choice = Literal["inherit", "allow", "ask", "block"]
#: What a corrupt or unknown stored value is reported as; never writable.
type StoredChoice = Choice | Literal["invalid"]
type EffectiveResult = Literal["allow", "ask", "block"]

#: The wire catalog, in the order clients show the rows.
CATEGORIES: tuple[CategoryId, ...] = (
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
)
CHOICES: tuple[Choice, ...] = ("inherit", "allow", "ask", "block")

# Inherit under Ask Risky asks for these; the other three inherit Allow.
_ASK_RISKY_ASKS: frozenset[CategoryId] = frozenset({"payment", "send", "delete", "system_settings"})
_RANK: dict[EffectiveResult, int] = {"allow": 0, "ask": 1, "block": 2}
# Column names are fixed here, never built from request input.
_COLUMNS: dict[CategoryId, str] = {category: f'"{category}"' for category in CATEGORIES}
_SELECT = (
    "SELECT revision, "
    + ", ".join(_COLUMNS[category] for category in CATEGORIES)
    + " FROM permission_policy WHERE id = 1"
)


class PolicyCorruptError(RuntimeError):
    """The policy row or its revision is unreadable; fail closed."""


class StalePolicyRevisionError(RuntimeError):
    """The caller's revision is not the stored revision."""


class PolicyLooseningError(RuntimeError):
    """The change would loosen the policy in at least one approval mode."""


@dataclass(frozen=True, slots=True)
class CategoryChoice:
    category: CategoryId
    choice: StoredChoice


@dataclass(frozen=True, slots=True)
class Policy:
    revision: int
    categories: tuple[CategoryChoice, ...]

    def choice_for(self, category: CategoryId) -> StoredChoice:
        for row in self.categories:
            if row.category == category:
                return row.choice
        raise KeyError(category)


def effective_result(
    category: CategoryId, choice: StoredChoice, mode: ApprovalMode
) -> EffectiveResult:
    """Resolve one choice under one approval mode; explicit Ask/Block win.

    A corrupt stored value (``invalid``) blocks in every mode.
    """
    if choice == "invalid":
        return "block"
    if choice != "inherit":
        return choice
    if mode == "ask_risky" and category in _ASK_RISKY_ASKS:
        return "ask"
    return "allow"


def is_loosening(category: CategoryId, current: StoredChoice, proposed: Choice) -> bool:
    """True when the proposal is weaker than the current choice in any mode."""
    modes: tuple[ApprovalMode, ...] = ("ask_risky", "full_auto")
    return any(
        _RANK[effective_result(category, proposed, mode)]
        < _RANK[effective_result(category, current, mode)]
        for mode in modes
    )


def _policy_from_row(row: tuple[object, ...] | None) -> Policy:
    if row is None or len(row) != len(CATEGORIES) + 1:
        raise PolicyCorruptError("the permission policy row is missing")
    revision = row[0]
    if type(revision) is not int or revision < 1:
        raise PolicyCorruptError("the permission policy revision is unreadable")
    categories: list[CategoryChoice] = []
    for category, stored in zip(CATEGORIES, row[1:], strict=True):
        choice: StoredChoice = stored if stored in CHOICES else "invalid"
        categories.append(CategoryChoice(category, choice))
    return Policy(revision, tuple(categories))


def _read(connection: sqlite3.Connection) -> Policy:
    try:
        row = cast("tuple[object, ...] | None", connection.execute(_SELECT).fetchone())
    except sqlite3.Error as error:
        raise PolicyCorruptError("the permission policy table is unreadable") from error
    return _policy_from_row(row)


@dataclass(frozen=True, slots=True)
class PolicyStore:
    """The singleton ``permission_policy`` row in the engine SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        initialize_database(self.database_path)

    def read(self) -> Policy:
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            return _read(connection)

    def patch(self, category: CategoryId, choice: Choice, expected_revision: int) -> Policy:
        """Tighten one category and bump the revision in the same transaction.

        Loosening is refused here, not only in the API layer, so no caller
        can widen the policy without the device proof a later task adds.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = _read(connection)
            if current.revision != expected_revision:
                raise StalePolicyRevisionError("the permission policy revision has moved")
            if is_loosening(category, current.choice_for(category), choice):
                raise PolicyLooseningError("loosening needs device proof")
            cursor = connection.execute(
                f"UPDATE permission_policy SET {_COLUMNS[category]} = ?,"
                " revision = revision + 1 WHERE id = 1 AND revision = ?",
                (choice, expected_revision),
            )
            if cursor.rowcount != 1:
                raise StalePolicyRevisionError("the permission policy revision has moved")
            return _read(connection)
