"""Proposed memory rows and per-chat capture counts (task 544).

A shadow reflection pass writes its accepted ops here as
``memory_changes`` rows in state ``proposed``, in the same transaction
as its ``memory_reflection_captures`` row, so a pass is never
half-recorded. Both file hashes carry the current MEMORY.md hash,
pinning the judged snapshot for a later promotion to re-validate.
``key_state`` and reconcile never read proposed rows.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from maxd.memory.entries import key_hash
from maxd.store.db import connect, initialize_database


@dataclass(frozen=True, slots=True)
class ProposedRow:
    """One accepted op as its proposed history row will read."""

    op: str
    key: str
    section: str | None
    section_before: str | None
    before: str | None
    after: str | None
    source: str | None
    quote: str | None
    why: str
    evidence_at: datetime | None


@dataclass(frozen=True, slots=True)
class CaptureCounts:
    """One chat's shadow passes and the two rates derived from them.

    The primary ``capture_rate`` is accepted ops per reflection pass:
    how much memory one pass over this chat captures. The
    ``checker_acceptance_rate`` is accepted over proposed: how much of
    what the model proposed the checker let through. Each is None
    when its denominator is zero — a rate over no passes or no
    proposals would read as failure or success it never earned.
    """

    passes: int
    proposed: int
    accepted: int

    @property
    def capture_rate(self) -> float | None:
        return self.accepted / self.passes if self.passes else None

    @property
    def checker_acceptance_rate(self) -> float | None:
        return self.accepted / self.proposed if self.proposed else None


@dataclass(frozen=True, slots=True)
class MemoryProposedStore:
    """Shadow reflection rows in the one SQLite store."""

    database_path: Path

    def _connect(self) -> sqlite3.Connection:
        initialize_database(self.database_path)
        connection = connect(self.database_path)
        # A forget blanks proposed text too; the blanking must
        # overwrite, not just unlink pages (see memory_history).
        _ = connection.execute("PRAGMA secure_delete = ON")
        return connection

    def record_shadow(
        self,
        conversation_id: str,
        batch_id: str,
        rows: tuple[ProposedRow, ...],
        proposed_count: int,
        file_sha256: str,
        now: datetime,
    ) -> None:
        """One pass's proposed rows and its capture count, together.

        The capture row lands even when nothing was accepted, so an
        empty pass still counts toward the chat's capture rate.
        """
        if proposed_count < len(rows):
            raise ValueError(
                f"proposed_count {proposed_count} is below the {len(rows)} accepted rows"
            )
        stamp = now.astimezone(UTC).isoformat()
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            for row in rows:
                connection.execute(
                    "INSERT INTO memory_changes (batch_id, state, actor, op, key_hash,"
                    " section, section_before, before_text, after_text, source,"
                    " evidence_at, file_before_sha256, file_after_sha256, created_at,"
                    " conversation_id, entry_key, why, quote)"
                    " VALUES (?, 'proposed', 'reflection', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,"
                    " ?, ?, ?, ?)",
                    (
                        batch_id,
                        row.op,
                        key_hash(row.key),
                        row.section,
                        row.section_before,
                        row.before,
                        row.after,
                        row.source,
                        row.evidence_at.astimezone(UTC).isoformat() if row.evidence_at else None,
                        file_sha256,
                        file_sha256,
                        stamp,
                        conversation_id,
                        row.key,
                        row.why,
                        row.quote,
                    ),
                )
            connection.execute(
                "INSERT INTO memory_reflection_captures"
                " (conversation_id, batch_id, proposed, accepted, created_at)"
                " VALUES (?, ?, ?, ?, ?)",
                (conversation_id, batch_id, proposed_count, len(rows), stamp),
            )

    def capture_counts(self, conversation_id: str) -> CaptureCounts:
        """The chat's recorded shadow passes, summed."""
        with closing(self._connect()) as connection:
            passes, proposed, accepted = connection.execute(
                "SELECT COUNT(*), COALESCE(SUM(proposed), 0), COALESCE(SUM(accepted), 0)"
                " FROM memory_reflection_captures WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
        return CaptureCounts(passes, proposed, accepted)
