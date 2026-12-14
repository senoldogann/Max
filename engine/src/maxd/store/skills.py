"""Durable owner review and invocation pinning for SQLite-backed skills."""

import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from string import hexdigits
from time import time
from typing import Literal, cast
from uuid import uuid4

from maxd.store.db import connect, initialize_database
from maxd.store.run_wake import notify_run_changed
from maxd.store.skill_cancel import cancel_waiting_skill_runs
from maxd.store.skill_content import SkillError as SkillError
from maxd.store.skill_content import content_digest, validate_body

MAX_PENDING = 16
MAX_SAVED = 100
PROPOSAL_TTL_SECONDS = 7 * 24 * 60 * 60
type ProposalStatus = Literal["pending", "approved", "declined", "expired"]
type Decision = Literal["approve", "decline"]


@dataclass(frozen=True, slots=True)
class Proposal:
    id: str
    run_id: str
    conversation_id: str
    slug: str | None = field(repr=False)
    title: str | None = field(repr=False)
    instructions: str | None = field(repr=False)
    digest: str
    status: ProposalStatus
    created_at: float
    expires_at: float
    decided_at: float | None
    skill_id: str | None


@dataclass(frozen=True, slots=True)
class Skill:
    id: str
    slug: str = field(repr=False)
    revision: int
    title: str | None = field(repr=False)
    instructions: str | None = field(repr=False)
    retired_at: float | None


@dataclass(frozen=True, slots=True)
class InvocationPin:
    skill_id: str
    revision: int
    request_digest: str


_PROPOSAL_FIELDS = (
    "id, run_id, conversation_id, slug, title, instructions, digest,"
    " status, created_at, expires_at, decided_at, skill_id"
)
_CURRENT_SKILL = """
SELECT s.id, s.slug, s.revision, v.title, v.instructions, s.retired_at
FROM saved_skills s LEFT JOIN skill_revisions v
ON v.skill_id = s.id AND v.revision = s.revision AND s.retired_at IS NULL
"""
type _ProposalRow = tuple[
    str,
    str,
    str,
    str | None,
    str | None,
    str | None,
    str,
    ProposalStatus,
    float,
    float,
    float | None,
    str | None,
]
type _SkillRow = tuple[str, str, int, str | None, str | None, float | None]


def _fetch_proposal(db: sqlite3.Connection, proposal_id: str) -> Proposal | None:
    row = cast(
        "_ProposalRow | None",
        db.execute(
            f"SELECT {_PROPOSAL_FIELDS} FROM skill_proposals WHERE id = ?", (proposal_id,)
        ).fetchone(),
    )
    return Proposal(*row) if row is not None else None


def _current(db: sqlite3.Connection, skill_id: str) -> Skill | None:
    row = cast(
        "_SkillRow | None", db.execute(_CURRENT_SKILL + " WHERE s.id = ?", (skill_id,)).fetchone()
    )
    return Skill(*row) if row is not None else None


def active_revision(db: sqlite3.Connection, skill_id: str, revision: int) -> Skill:
    """Check id and observed revision within the caller's admission write transaction."""
    if not db.in_transaction:
        raise RuntimeError("skill admission requires a write transaction")
    current = _current(db, skill_id)
    if current is None or current.retired_at is not None or current.instructions is None:
        raise SkillError("skill_unavailable")
    if current.revision != revision:
        raise SkillError("skill_changed")
    return current


def pin_invocation(
    db: sqlite3.Connection, run_id: str, skill_id: str, revision: int, request_digest: str
) -> None:
    """Pin an accepted message's invocation in its admission write transaction."""
    active_revision(db, skill_id, revision)
    db.execute(
        "INSERT INTO skill_invocations (run_id, skill_id, revision, request_digest)"
        " VALUES (?, ?, ?, ?)",
        (run_id, skill_id, revision, request_digest),
    )


def invocation_pin(db: sqlite3.Connection, run_id: str) -> InvocationPin | None:
    row = cast(
        "tuple[str, int, str] | None",
        db.execute(
            "SELECT skill_id, revision, request_digest FROM skill_invocations WHERE run_id = ?",
            (run_id,),
        ).fetchone(),
    )
    return InvocationPin(*row) if row is not None else None


def _expire(db: sqlite3.Connection, stamp: float) -> None:
    db.execute(
        "UPDATE skill_proposals SET status = 'expired', decided_at = ?,"
        " slug = NULL, title = NULL, instructions = NULL"
        " WHERE status = 'pending' AND expires_at <= ?",
        (stamp, stamp),
    )


def _interactive_source(db: sqlite3.Connection, run_id: str) -> str | None:
    row = cast(
        "tuple[str] | None",
        db.execute(
            "SELECT r.conversation_id FROM runs r JOIN conversations c ON c.id = r.conversation_id"
            " WHERE r.id = ? AND r.status = 'running' AND r.schedule_id IS NULL"
            " AND c.kind = 'chat' AND c.title_kind = 'literal' AND EXISTS ("
            " SELECT 1 FROM messages m WHERE m.run_id = r.id AND m.role = 'user'"
            " AND m.conversation_id = c.id)",
            (run_id,),
        ).fetchone(),
    )
    return row[0] if row is not None else None


def _full(db: sqlite3.Connection, sql: str, limit: int) -> bool:
    return db.execute(sql, (limit - 1,)).fetchone() is not None


def _approve(db: sqlite3.Connection, proposal: Proposal) -> str | SkillError:
    slug, title, instructions = proposal.slug, proposal.title, proposal.instructions
    assert slug is not None and title is not None and instructions is not None
    if db.execute("SELECT 1 FROM saved_skills WHERE slug = ?", (slug,)).fetchone():
        return SkillError("skill_slug_taken")
    if _full(db, "SELECT 1 FROM saved_skills WHERE retired_at IS NULL LIMIT 1 OFFSET ?", MAX_SAVED):
        return SkillError("skill_limit")
    skill_id = uuid4().hex
    db.execute("INSERT INTO saved_skills VALUES (?, ?, 1, NULL)", (skill_id, slug))
    db.execute("INSERT INTO skill_revisions VALUES (?, 1, ?, ?)", (skill_id, title, instructions))
    return skill_id


def _decide(
    db: sqlite3.Connection, proposal_id: str, digest: str, decision: Decision, stamp: float
) -> Proposal | SkillError:
    proposal = _fetch_proposal(db, proposal_id)
    if proposal is None or proposal.status == "expired":
        return SkillError("skill_proposal_unavailable")
    if proposal.digest != digest:
        return SkillError("skill_digest_mismatch")
    target: ProposalStatus = "approved" if decision == "approve" else "declined"
    if proposal.status != "pending":
        return proposal if proposal.status == target else SkillError("skill_decision_conflict")
    if decision == "approve":
        result = _approve(db, proposal)
        if isinstance(result, SkillError):
            return result
        db.execute(
            "UPDATE skill_proposals SET status = 'approved', skill_id = ?, decided_at = ?"
            " WHERE id = ?",
            (result, stamp, proposal_id),
        )
    else:
        db.execute(
            "UPDATE skill_proposals SET status = 'declined', decided_at = ?,"
            " slug = NULL, title = NULL, instructions = NULL WHERE id = ?",
            (stamp, proposal_id),
        )
    updated = _fetch_proposal(db, proposal_id)
    assert updated is not None
    return updated


class SkillStore:
    """Durable skill rows; the caller authenticates and enforces provenance."""

    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _write(self) -> Generator[sqlite3.Connection]:
        initialize_database(self.path)
        with closing(connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def propose(
        self, run_id: str, slug: str, title: str, instructions: str, *, now: float | None = None
    ) -> Proposal:
        digest = content_digest(slug, title, instructions)
        with self._write() as db:
            stamp = time() if now is None else now
            _expire(db, stamp)
            source = _interactive_source(db, run_id)
            if source is None:
                raise SkillError("skill_proposal_unavailable")
            if db.execute("SELECT 1 FROM skill_proposals WHERE run_id = ?", (run_id,)).fetchone():
                raise SkillError("skill_proposal_exists")
            if _full(
                db,
                "SELECT 1 FROM skill_proposals WHERE status = 'pending' LIMIT 1 OFFSET ?",
                MAX_PENDING,
            ):
                raise SkillError("skill_limit")
            proposal = Proposal(
                uuid4().hex,
                run_id,
                source,
                slug,
                title,
                instructions,
                digest,
                "pending",
                stamp,
                stamp + PROPOSAL_TTL_SECONDS,
                None,
                None,
            )
            db.execute(
                f"INSERT INTO skill_proposals ({_PROPOSAL_FIELDS}) VALUES ("
                "?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, NULL, NULL)",
                (
                    proposal.id,
                    run_id,
                    source,
                    slug,
                    title,
                    instructions,
                    digest,
                    proposal.created_at,
                    proposal.expires_at,
                ),
            )
        return proposal

    def expire(self) -> None:
        """Purge expired bodies; owner reads/decisions also do this lazily."""
        with self._write() as db:
            _expire(db, time())

    def proposal(self, proposal_id: str, *, now: float | None = None) -> Proposal | None:
        with self._write() as db:
            _expire(db, time() if now is None else now)
            return _fetch_proposal(db, proposal_id)

    def pending_references(
        self, conversation_id: str, *, now: float | None = None
    ) -> dict[str, str]:
        with self._write() as db:
            _expire(db, time() if now is None else now)
            return dict(
                db.execute(
                    "SELECT run_id, id FROM skill_proposals"
                    " WHERE conversation_id = ? AND status = 'pending'",
                    (conversation_id,),
                )
            )

    def decide(
        self, proposal_id: str, digest: str, decision: Decision, *, now: float | None = None
    ) -> Proposal:
        if decision not in ("approve", "decline"):
            raise SkillError("skill_invalid")
        if len(digest) != 64 or not all(char in hexdigits for char in digest):
            raise SkillError("skill_digest_mismatch")
        with self._write() as db:
            stamp = time() if now is None else now
            _expire(db, stamp)
            result = _decide(db, proposal_id, digest, decision, stamp)
        if isinstance(result, SkillError):
            raise result
        return result

    def catalog(self) -> list[Skill]:
        initialize_database(self.path)
        with closing(connect(self.path)) as db:
            rows = cast(
                "list[_SkillRow]",
                db.execute(
                    _CURRENT_SKILL + " WHERE s.retired_at IS NULL ORDER BY s.slug"
                ).fetchall(),
            )
        return [Skill(*row) for row in rows]

    def get(self, skill_id: str) -> Skill | None:
        initialize_database(self.path)
        with closing(connect(self.path)) as db:
            skill = _current(db, skill_id)
        return skill if skill is not None and skill.retired_at is None else None

    def edit(self, skill_id: str, revision: int, title: str, instructions: str) -> Skill:
        validate_body(title, instructions)
        with self._write() as db:
            current = active_revision(db, skill_id, revision)
            db.execute(
                "INSERT INTO skill_revisions VALUES (?, ?, ?, ?)",
                (skill_id, revision + 1, title, instructions),
            )
            db.execute(
                "UPDATE saved_skills SET revision = ? WHERE id = ?", (revision + 1, skill_id)
            )
        return Skill(skill_id, current.slug, revision + 1, title, instructions, None)

    def delete(self, skill_id: str, revision: int) -> Skill:
        with self._write() as db:
            current = _current(db, skill_id)
            if current is None:
                raise SkillError("skill_unavailable")
            if current.revision != revision:
                raise SkillError("skill_changed")
            if current.retired_at is not None:
                return current
            now = datetime.now(UTC)
            stamp = now.timestamp()
            db.execute("UPDATE saved_skills SET retired_at = ? WHERE id = ?", (stamp, skill_id))
            stopped = cancel_waiting_skill_runs(db, skill_id, now.isoformat())
            db.execute(
                "DELETE FROM skill_revisions WHERE skill_id = ? AND NOT EXISTS ("
                " SELECT 1 FROM skill_invocations i JOIN runs r ON r.id = i.run_id"
                " WHERE i.skill_id = skill_revisions.skill_id"
                " AND i.revision = skill_revisions.revision"
                " AND r.status IN ('queued', 'running'))",
                (skill_id,),
            )
        for run_id in stopped:
            notify_run_changed(self.path, run_id)
        return Skill(skill_id, current.slug, revision, None, None, stamp)

    def invocation_skill(self, run_id: str) -> Skill | None:
        """Read only an active run's exact accepted revision, never the current pointer."""
        initialize_database(self.path)
        with closing(connect(self.path)) as db:
            row = cast(
                "_SkillRow | None",
                db.execute(
                    "SELECT s.id, s.slug, v.revision, v.title, v.instructions, NULL"
                    " FROM skill_invocations i JOIN runs r ON r.id = i.run_id"
                    " JOIN saved_skills s ON s.id = i.skill_id"
                    " JOIN skill_revisions v ON v.skill_id = i.skill_id AND v.revision = i.revision"
                    " WHERE i.run_id = ? AND r.status IN ('queued', 'running')",
                    (run_id,),
                ).fetchone(),
            )
        return Skill(*row) if row is not None else None
