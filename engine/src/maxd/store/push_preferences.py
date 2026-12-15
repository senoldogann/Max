"""Which pushes the owner wants, beside the rows those pushes are about.

Task 334. Four kinds exist, one per switch in the apps: ``approval``,
``finished``, ``blocked`` and ``question``. A missing row means on, so a
store written before this table pushes exactly as it did.

An approval push cannot be turned off while an approval waits: the write
raises :class:`ApprovalWaitingError` and the route answers 409, so the app
can say why the switch stays on. The read applies the same rule to a row
saved while nothing waited, so the owner is never left with an approval
that cannot reach the phone.
"""

from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from maxd.store.db import connect, initialize_database

#: The four switches, in the order the apps show them.
type PushKind = Literal["approval", "finished", "blocked", "question"]
PUSH_KINDS: tuple[PushKind, ...] = ("approval", "finished", "blocked", "question")
#: Why a switch cannot move; the apps word the reason in their own language.
type PushLockReason = Literal["approval_waiting"]


class UnknownPushKind(ValueError):
    """The caller named a kind that has no switch."""


class ApprovalWaitingError(RuntimeError):
    """An approval waits, so its push stays on."""


def kind_of(raw: str) -> PushKind:
    """Narrow a path segment to a switch, or raise ``UnknownPushKind``."""
    for kind in PUSH_KINDS:
        if raw == kind:
            return kind
    raise UnknownPushKind(raw)


def _now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class PushPreferenceStore:
    """The ``push_preferences`` table in the engine's SQLite store."""

    database_path: Path

    def initialize(self) -> None:
        initialize_database(self.database_path)

    def approval_waits(self) -> bool:
        """True while at least one approval is pending (the broker's own rows)."""
        self.initialize()
        with closing(connect(self.database_path)) as db:
            row = cast(
                "tuple[int] | None",
                db.execute("SELECT 1 FROM approvals WHERE status = 'pending' LIMIT 1").fetchone(),
            )
        return row is not None

    def read(self) -> dict[PushKind, bool]:
        """Every switch with its effective value; approval is on while one waits."""
        self.initialize()
        stored: dict[str, bool] = {}
        with closing(connect(self.database_path)) as db:
            rows = cast(
                "list[tuple[str, int]]",
                db.execute("SELECT kind, enabled FROM push_preferences").fetchall(),
            )
        for kind, enabled in rows:
            stored[kind] = bool(enabled)
        values: dict[PushKind, bool] = {kind: stored.get(kind, True) for kind in PUSH_KINDS}
        if self.approval_waits():
            values["approval"] = True
        return values

    def enabled(self, kind: PushKind) -> bool:
        """The effective value of one switch, read at the moment of a push."""
        return self.read()[kind]

    def lock_reason(self, kind: PushKind) -> PushLockReason | None:
        """Why ``kind`` cannot be turned off now, or None when it can."""
        if kind == "approval" and self.approval_waits():
            return "approval_waiting"
        return None

    def set(self, kind: PushKind, enabled: bool) -> dict[PushKind, bool]:
        """Save one switch, unless an approval waits; a refusal writes nothing."""
        self.initialize()
        if not enabled and self.lock_reason(kind) is not None:
            raise ApprovalWaitingError(kind)
        with closing(connect(self.database_path)) as db, db:
            db.execute(
                "INSERT INTO push_preferences (kind, enabled, updated_at) VALUES (?, ?, ?)"
                " ON CONFLICT(kind) DO UPDATE SET enabled = excluded.enabled,"
                " updated_at = excluded.updated_at",
                (kind, int(enabled), _now()),
            )
        return self.read()
