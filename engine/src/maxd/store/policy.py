"""The permission policy store: seven category choices and one revision.

The approval gate reads this policy on every check and a paired device
can tighten it (see ``docs/permissions.md``). A stored
value outside the validated sets fails closed: reads report it as
``invalid`` with an effective Block, never as Allow.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from maxd.schedules.models import ApprovalMode
from maxd.store.db import connect, initialize_database
from maxd.store.device_proof import (
    CHALLENGE_TTL_SECONDS,
    canonical_policy_bytes,
    decode_base64url,
    new_challenge_id,
    new_nonce,
    verify_proof_signature,
)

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


class PolicyProofError(RuntimeError):
    """A loosening proof failed; the reason stays in the log, never the client."""


@dataclass(frozen=True, slots=True)
class PolicyChallenge:
    """A single-use loosening challenge, bound to the device that asked."""

    challenge_id: str
    nonce: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class PolicyProof:
    """The proof a loosening PATCH carries: whose challenge, whose signature."""

    device_id: int
    challenge_id: str
    signature: str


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


def _write(
    connection: sqlite3.Connection,
    category: CategoryId,
    choice: Choice,
    expected_revision: int,
) -> None:
    cursor = connection.execute(
        f"UPDATE permission_policy SET {_COLUMNS[category]} = ?,"
        " revision = revision + 1 WHERE id = 1 AND revision = ?",
        (choice, expected_revision),
    )
    if cursor.rowcount != 1:
        raise StalePolicyRevisionError("the permission policy revision has moved")


def _verify_proof(
    connection: sqlite3.Connection,
    category: CategoryId,
    old: StoredChoice,
    new: Choice,
    revision: int,
    proof: "PolicyProof",
    now: datetime,
) -> None:
    """Check the challenge and the signature; any failure refuses the write."""
    row = cast(
        "tuple[int, str, float, float | None] | None",
        connection.execute(
            "SELECT device_id, nonce, expires_at, consumed_at FROM policy_challenges"
            " WHERE challenge_id = ?",
            (proof.challenge_id,),
        ).fetchone(),
    )
    if row is None:
        raise PolicyProofError("unknown challenge")
    challenge_device, nonce, expires_at, consumed_at = row
    if challenge_device != proof.device_id:
        raise PolicyProofError("challenge belongs to another device")
    if consumed_at is not None:
        raise PolicyProofError("challenge already consumed")
    if expires_at <= now.timestamp():
        raise PolicyProofError("challenge expired")
    key_row = cast(
        "tuple[str | None] | None",
        connection.execute(
            "SELECT proof_public_key FROM devices WHERE id = ?", (proof.device_id,)
        ).fetchone(),
    )
    key = key_row[0] if key_row is not None else None
    if key is None:
        raise PolicyProofError("device has no enrolled proof key")
    try:
        der = decode_base64url(key)
    except ValueError:
        raise PolicyProofError("stored proof key is unreadable") from None
    canonical = canonical_policy_bytes(proof.device_id, category, old, new, revision, nonce)
    if not verify_proof_signature(der, proof.signature, canonical):
        raise PolicyProofError("signature does not verify")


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
            _write(connection, category, choice, expected_revision)
            return _read(connection)

    def create_challenge(self, device_id: int, now: datetime) -> PolicyChallenge:
        """Issue a single-use loosening challenge bound to one device."""
        self.initialize()
        challenge = PolicyChallenge(
            new_challenge_id(),
            new_nonce(),
            now + timedelta(seconds=CHALLENGE_TTL_SECONDS),
        )
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute(
                "INSERT INTO policy_challenges (challenge_id, device_id, nonce, expires_at)"
                " VALUES (?, ?, ?, ?)",
                (
                    challenge.challenge_id,
                    device_id,
                    challenge.nonce,
                    challenge.expires_at.timestamp(),
                ),
            )
        return challenge

    def patch_with_proof(
        self,
        category: CategoryId,
        choice: Choice,
        expected_revision: int,
        proof: PolicyProof,
        now: datetime,
    ) -> Policy:
        """Apply one category change on a verified device proof.

        A tightening with a proof attached writes without consuming the
        challenge; a loosening verifies the challenge and the signature,
        then consumes the challenge in the same transaction as the write.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = _read(connection)
            if current.revision != expected_revision:
                raise StalePolicyRevisionError("the permission policy revision has moved")
            old = current.choice_for(category)
            if is_loosening(category, old, choice):
                _verify_proof(connection, category, old, choice, expected_revision, proof, now)
                connection.execute(
                    "UPDATE policy_challenges SET consumed_at = ? WHERE challenge_id = ?",
                    (now.timestamp(), proof.challenge_id),
                )
            _write(connection, category, choice, expected_revision)
            return _read(connection)
