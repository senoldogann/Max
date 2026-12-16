"""The approval gate's per-step read: policy and run state in one statement.

The gate re-reads both before every step of a multi-step act, so the
read is one connection and one SELECT: the run's state and the policy
row come from the same snapshot, and a locked database costs one busy
timeout, not one per table. Callers on the event loop run this in a
thread; a locked database must never hold the loop (task 397).
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from maxd.store.db import connect, initialize_database
from maxd.store.policy import (
    CATEGORIES,
    Policy,
    PolicyCorruptError,
    PolicyStore,
    policy_from_row,
)
from maxd.store.site_rules import SITE_RULE_CATEGORY, SiteRule

# Column names are fixed here, never built from request input. The LEFT
# JOIN keeps one row when the policy row is missing, so the run state
# still reads and the policy reports corrupt.
_SELECT = (
    "SELECT EXISTS(SELECT 1 FROM runs WHERE id = ? AND status = 'running'),"
    " p.revision, "
    + ", ".join(f'p."{category}"' for category in CATEGORIES)
    # Never ask (task 830) rides the same snapshot; the gate does not
    # read the mode yet, that is the gate slice.
    + ", p.never_ask"
    # The per-site Web rule for this step (task 246).
    + ", EXISTS(SELECT 1 FROM permission_site_rules"
    " WHERE category = ? AND scheme = ? AND host = ?)"
    + " FROM (SELECT 1) AS one LEFT JOIN permission_policy AS p ON p.id = 1"
)


@dataclass(frozen=True, slots=True)
class GateState:
    """One snapshot for a gate decision.

    ``policy`` is ``None`` when the policy row is unreadable; the gate
    fails closed on it, exactly as it did on ``PolicyCorruptError``.
    """

    policy: Policy | None
    running: bool
    #: A stored per-site rule allows this step's exact scheme and host.
    site_allowed: bool = False


def read_gate_state(database_path: Path, run_id: str, rule: SiteRule | None = None) -> GateState:
    """Read the policy and whether ``run_id`` is running, on one connection.

    A database that cannot be read at all (locked past the busy
    timeout, corrupt) fails closed both ways: no policy, not running.
    The gate then refuses with its usual texts instead of raising out
    of a step that was about to act.
    """
    initialize_database(database_path)
    try:
        with closing(connect(database_path)) as connection:
            row = cast(
                "tuple[object, ...] | None",
                connection.execute(
                    _SELECT,
                    (
                        run_id,
                        SITE_RULE_CATEGORY,
                        rule.scheme if rule else "",
                        rule.host if rule else "",
                    ),
                ).fetchone(),
            )
    except sqlite3.Error:
        return GateState(None, False)
    if row is None:  # The LEFT JOIN always yields one row; fail closed anyway.
        return GateState(None, False)
    try:
        policy: Policy | None = policy_from_row(row[1:-1])
    except PolicyCorruptError:
        policy = None
    return GateState(policy, bool(row[0]), bool(row[-1]))


def snapshot_gate_state(
    policy_store: PolicyStore,
    approvals_path: Path,
    is_running: Callable[[str], bool],
    run_id: str,
    rule: SiteRule | None,
) -> GateState:
    """The policy and the run state, fresh, in one read.

    Both stores sit on the one engine database, so the read is one
    statement on one connection. A gate built over two databases (no
    production wiring does) keeps the separate reads rather than reading
    the run state from the policy's database. Synchronous: async callers
    run it in a thread.
    """
    if policy_store.database_path == approvals_path:
        return read_gate_state(approvals_path, run_id, rule)
    try:
        policy: Policy | None = policy_store.read()
    except PolicyCorruptError:
        policy = None
    site_allowed = rule is not None and rule in policy_store.site_rules()
    return GateState(policy, is_running(run_id), site_allowed)
