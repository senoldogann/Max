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
from maxd.store.site_rules import SiteRule, list_site_rules, remove_site_rule

type CategoryId = Literal[
    "web_browsing",
    "desktop_control",
    "memory",
    "payment",
    "send",
    "delete",
    "system_settings",
    "run_commands",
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
    "run_commands",
)
CHOICES: tuple[Choice, ...] = ("inherit", "allow", "ask", "block")

# Inherit under Ask Risky asks for these; the other three inherit Allow.
_ASK_RISKY_ASKS: frozenset[CategoryId] = frozenset(
    {"payment", "send", "delete", "system_settings", "run_commands"}
)
#: What a tainted conversation asks for even where the policy resolves to
#: Allow, Full Auto included (docs/architecture/hands.md, task 319): a
#: command an injected page could have written, and a delete (a move to
#: the Trash, task 322) it could have asked for. ``system_settings`` is
#: also where the desktop steps the classifier recognizes land: a submit
#: key (Return, Enter, Cmd+Return) in a terminal, Cmd+R or a Run item in a
#: script editor, opening a local page, a settings change (fix-312-r4
#: review). That covers only what the classifier recognizes. Other desktop
#: routes still run code, send or delete with no card in a tainted chat,
#: Ask Risky included (recheck-312-r4 findings 1 to 5: Ctrl+J in a
#: terminal, an invisible character in a menu path, a menu command's
#: keyboard shortcut, an editor's built-in terminal, a Save panel); they
#: predate taint and are a follow-up task. Memory writes ask by tool name
#: instead (``maxd.agent.taint``), since a memory read never asks.
_TAINT_ASKS: frozenset[CategoryId] = frozenset({"run_commands", "system_settings", "delete"})
_RANK: dict[EffectiveResult, int] = {"allow": 0, "ask": 1, "block": 2}
# Column names are fixed here, never built from request input.
_COLUMNS: dict[CategoryId, str] = {category: f'"{category}"' for category in CATEGORIES}
_SELECT = (
    "SELECT revision, "
    + ", ".join(_COLUMNS[category] for category in CATEGORIES)
    + ", never_ask FROM permission_policy WHERE id = 1"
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
    #: The stored per-site Web rules (task 246), host order. Empty when
    #: read from a gate snapshot row, which checks rules separately.
    site_rules: tuple[SiteRule, ...] = ()
    #: Never ask mode (task 830): stored on the policy row and read in
    #: the same snapshot as the choices, so no decision mixes a stale
    #: mode with fresh categories.
    never_ask: bool = False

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
    category: CategoryId,
    choice: StoredChoice,
    mode: ApprovalMode,
    tainted: bool,
    never_ask: bool = False,
) -> EffectiveResult:
    """What the gate does for one category in a run: the policy's effect,
    raised from Allow to Ask where a tainted conversation must ask.

    Taint never weakens a result. Never ask (task 830) turns an Ask
    from the policy or Ask Risky into Allow, but never the taint ask:
    the instruction may come from a hostile page. Block/corrupt still
    block. ``effective_result`` never sees the mode.
    """
    result = effective_result(category, choice, mode)
    if result == "block":
        return result
    if taint_asks(category, tainted):
        return "ask"
    if never_ask:
        return "allow"
    return result


def taint_asks(category: CategoryId, tainted: bool) -> bool:
    """Whether a tainted conversation must ask for ``category`` in every mode."""
    return tainted and category in _TAINT_ASKS


def policy_never_ask(connection: sqlite3.Connection) -> bool:
    """Whether Never ask is on, in the caller's transaction (task
    830); an unreadable policy never reads as on."""
    try:
        return _read(connection).never_ask
    except PolicyCorruptError:
        return False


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
    if row is None or len(row) != len(CATEGORIES) + 2:
        raise PolicyCorruptError("the permission policy row is missing")
    revision = row[0]
    if type(revision) is not int or revision < 1:
        raise PolicyCorruptError("the permission policy revision is unreadable")
    categories: list[CategoryChoice] = []
    for category, stored in zip(CATEGORIES, row[1:-1], strict=True):
        choice: StoredChoice = stored if stored in CHOICES else "invalid"
        categories.append(CategoryChoice(category, choice))
    # A stored mode outside {0, 1} is corrupt and fails closed, like a
    # corrupt choice: it can never read as "on" (task 830).
    never_ask = row[-1]
    if type(never_ask) is not int or never_ask not in (0, 1):
        raise PolicyCorruptError("the permission policy never_ask value is unreadable")
    return Policy(revision, tuple(categories), never_ask=bool(never_ask))


def _read(connection: sqlite3.Connection) -> Policy:
    try:
        row = cast("tuple[object, ...] | None", connection.execute(_SELECT).fetchone())
        rules = list_site_rules(connection)
    except sqlite3.Error as error:
        raise PolicyCorruptError("the permission policy table is unreadable") from error
    policy = policy_from_row(row)
    return Policy(policy.revision, policy.categories, rules, policy.never_ask)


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

    def site_rules(self) -> tuple[SiteRule, ...]:
        """The stored per-site Web rules (task 246), host order."""
        self.initialize()
        with closing(connect(self.database_path)) as connection:
            return list_site_rules(connection)

    def remove_site_rule(self, rule: SiteRule, expected_revision: int) -> Policy | None:
        """Remove one rule at ``expected_revision``; tightening, so no
        proof. None when no such rule is stored."""
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if _read(connection).revision != expected_revision:
                raise StalePolicyRevisionError("the permission policy revision has moved")
            if not remove_site_rule(connection, rule):
                return None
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

    def set_never_ask(
        self, enabled: bool, expected_revision: int, proof: PolicyProof | None
    ) -> Policy:
        """Move the Never ask mode (task 830) at ``expected_revision``.

        Turning it on is the largest loosening the policy has, so it
        needs the device proof signed over ``policy:never_ask``, ``off``
        to ``on``, the revision and purpose ``policy``; without one it
        raises ``PolicyLooseningError``. Turning it off tightens and
        needs no proof. Repeating the current state is a no-op: no
        proof is verified or consumed and the revision does not move.
        The stored category choices are never rewritten either way.
        """
        self.initialize()
        with closing(connect(self.database_path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            current = _read(connection)
            if current.revision != expected_revision:
                raise StalePolicyRevisionError("the permission policy revision has moved")
            if current.never_ask == enabled:
                return current
            if enabled:
                if proof is None:
                    raise PolicyLooseningError("loosening needs device proof")
                try:
                    verify_and_consume_proof(
                        connection,
                        DeviceProof(proof.device_id, proof.challenge_id, proof.signature),
                        "policy:never_ask",
                        "off",
                        "on",
                        str(expected_revision),
                        "policy",
                    )
                except DeviceProofError as error:
                    raise PolicyProofError(str(error)) from None
            cursor = connection.execute(
                "UPDATE permission_policy SET never_ask = ?,"
                " revision = revision + 1 WHERE id = 1 AND revision = ?",
                (1 if enabled else 0, expected_revision),
            )
            if cursor.rowcount != 1:
                raise StalePolicyRevisionError("the permission policy revision has moved")
            return _read(connection)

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
