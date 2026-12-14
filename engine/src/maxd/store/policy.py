"""The permission policy store: eight category choices and one revision.

The approval gate reads this policy on every check and a paired device
can tighten it (see ``docs/permissions.md``). A stored
value outside the validated sets fails closed: reads report it as
``invalid`` with an effective Block, never as Allow.
"""

import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from maxd.approvals.types import ApprovalCategory, EffectiveResult, StartRule
from maxd.schedules.models import ApprovalMode
from maxd.store.db import connect, initialize_database
from maxd.store.device_proof import (
    CHALLENGE_TTL_SECONDS,
    DeviceProof,
    DeviceProofError,
    new_challenge_id,
    new_nonce,
    verify_and_consume_proof,
)
from maxd.store.run_mode import current_mode_in

type CategoryId = ApprovalCategory
type Choice = Literal["inherit", "allow", "ask", "block"]
#: What a corrupt or unknown stored value is reported as; never writable.
type StoredChoice = Choice | Literal["invalid"]

#: The wire catalog, in the order clients show the rows.
CATEGORIES: tuple[CategoryId, ...] = (
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
    "run_commands",
)
CHOICES: tuple[Choice, ...] = ("inherit", "allow", "ask", "block")

# Inherit under Ask Risky asks for these; the other three inherit Allow.
_ASK_RISKY_ASKS: frozenset[CategoryId] = frozenset(
    {"payment", "send", "delete", "system_settings", "run_commands"}
)
#: What a tainted conversation asks for even where the policy resolves to
#: Allow, Full Auto included (docs/architecture/hands.md, task 319): a
#: command an injected page could have written. Memory writes ask by tool
#: name instead (``maxd.agent.taint``), since a memory read never asks.
_TAINT_ASKS: frozenset[CategoryId] = frozenset({"run_commands"})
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


class PolicyChallengeLimitError(RuntimeError):
    """The device already holds the maximum pending challenges."""


#: A device holds at most this many unconsumed, unexpired challenges.
MAX_PENDING_CHALLENGES_PER_DEVICE = 5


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


def gate_result(
    category: CategoryId, choice: StoredChoice, mode: ApprovalMode, tainted: bool
) -> EffectiveResult:
    """What the gate does for one category in a run: the policy's effect,
    raised from Allow to Ask where a tainted conversation must ask.

    Taint never weakens a result: Block and Ask stay as they are.
    """
    result = effective_result(category, choice, mode)
    if tainted and result == "allow" and category in _TAINT_ASKS:
        return "ask"
    return result


def stricter(first: EffectiveResult, second: EffectiveResult) -> EffectiveResult:
    """The stricter of two effective results: Block beats Ask beats Allow."""
    return first if _RANK[first] >= _RANK[second] else second


def start_rule(policy: Policy, mode: ApprovalMode) -> StartRule:
    """Every category's effective result under ``mode`` right now: the
    rule a run starting at this moment is bound to (task 386)."""
    return tuple(
        (category, effective_result(category, policy.choice_for(category), mode))
        for category in CATEGORIES
    )


#: The start rule bound when the policy is unreadable at claim time:
#: Block for every category, so a later repair does not broaden the run.
BLOCKED_START_RULE: StartRule = tuple((category, "block") for category in CATEGORIES)


def start_rule_in(connection: sqlite3.Connection, mode: ApprovalMode) -> StartRule | None:
    """The start rule read inside the transaction that binds a run's
    mode, so the two are bound at the same instant. ``None`` when the
    policy is unreadable: the caller logs it with the run's or the
    conversation's id and binds ``BLOCKED_START_RULE`` (task 386)."""
    try:
        return start_rule(_read(connection), mode)
    except PolicyCorruptError:
        return None


def allows_web_search(policy: Policy, mode: ApprovalMode) -> bool:
    """Whether a run may use the provider's own web search under this policy.

    The CLI's built-in search cannot pause for a card, so only Block
    turns it off; an Ask still applies to every Max browser tool.
    """
    return effective_result("web_browsing", policy.choice_for("web_browsing"), mode) != "block"


def policy_blocks(connection: sqlite3.Connection, categories: Iterable[CategoryId]) -> bool:
    """Whether any category is Blocked, read in the caller's transaction.

    The approval store checks this while opening a card, in the same
    transaction as the insert, so a Block landing between the gate's
    policy read and the card opening leaves no pending card the owner
    could allow (task 424). Only an explicit Block or an unreadable
    policy vetoes: the gate already decided the request asks, and an
    always-ask action under Allow must still open its card.
    """
    try:
        policy = _read(connection)
    except PolicyCorruptError:
        return True
    return any(policy.choice_for(category) in ("block", "invalid") for category in categories)


def is_loosening(category: CategoryId, current: StoredChoice, proposed: Choice) -> bool:
    """True when the proposal is weaker than the current choice in any mode."""
    modes: tuple[ApprovalMode, ...] = ("ask_risky", "full_auto")
    return any(
        _RANK[effective_result(category, proposed, mode)]
        < _RANK[effective_result(category, current, mode)]
        for mode in modes
    )


def policy_from_row(row: tuple[object, ...] | None) -> Policy:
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
    return policy_from_row(row)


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
) -> None:
    """Check the challenge and the signature, then consume the challenge."""
    try:
        verify_and_consume_proof(
            connection,
            DeviceProof(proof.device_id, proof.challenge_id, proof.signature),
            f"policy:{category}",
            old,
            new,
            str(revision),
            "policy",
        )
    except DeviceProofError as error:
        raise PolicyProofError(str(error)) from None


def _current_mode(
    connection: sqlite3.Connection, run_id: str, schedule_id: str | None
) -> ApprovalMode | None:
    """``current_mode_in`` with a store error raised as
    ``PolicyCorruptError``, like a policy read, so callers fail closed
    on one exception type."""
    try:
        return current_mode_in(connection, run_id, schedule_id)
    except sqlite3.Error as error:
        raise PolicyCorruptError("the current approval mode is unreadable") from error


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

    def current_mode(self, run_id: str, schedule_id: str | None) -> ApprovalMode | None:
        """The approval mode that holds now for a run (task 386; the
        rule is ``current_mode_in``). ``None`` when the run or its
        conversation is gone; the caller then keeps the run's start
        mode. A store error is ``PolicyCorruptError``."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            return _current_mode(connection, run_id, schedule_id)

    def read_with_current_mode(
        self, run_id: str, schedule_id: str | None
    ) -> tuple[Policy, ApprovalMode | None]:
        """The policy and the run's current mode, read in one read
        transaction, so one gate check sees one store state."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            try:
                connection.execute("BEGIN")
            except sqlite3.Error as error:
                raise PolicyCorruptError("the permission policy is unreadable") from error
            return _read(connection), _current_mode(connection, run_id, schedule_id)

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
        """Issue a single-use loosening challenge bound to one device.

        Expired or consumed rows for the device are pruned first, so a
        loop asking for challenges cannot grow the table; at most five
        pending challenges are held per device, and the sixth ask fails
        without writing anything.
        """
        self.initialize()
        challenge = PolicyChallenge(
            new_challenge_id(),
            new_nonce(),
            now + timedelta(seconds=CHALLENGE_TTL_SECONDS),
        )
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM policy_challenges WHERE device_id = ?"
                " AND (consumed_at IS NOT NULL OR expires_at <= ?)",
                (device_id, now.timestamp()),
            )
            pending = connection.execute(
                "SELECT COUNT(*) FROM policy_challenges WHERE device_id = ?",
                (device_id,),
            ).fetchone()
            if pending is not None and pending[0] >= MAX_PENDING_CHALLENGES_PER_DEVICE:
                raise PolicyChallengeLimitError("too many pending challenges for this device")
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
                _verify_proof(connection, category, old, choice, expected_revision, proof)
            _write(connection, category, choice, expected_revision)
            return _read(connection)
