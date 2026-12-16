"""Reflection trigger state and pass bookkeeping rows (task 544 slice 4): which
conversations may reflect now, the owner messages one pass reads, the daily
pass claim, and the watermark/failure writes a finished pass makes. Every
comparison is on the ``(created_at, id)`` pair with ``COALESCE(id, '')`` for a
stored NULL id, so a same-timestamp message deferred by a selection cap is
never skipped; a NULL watermark reads as the creation stamp, no id."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from maxd.memory.reflection_input import MessageIn
from maxd.memory.reflection_trigger import MAX_PASSES_PER_DAY, QUIET, TriggerState
from maxd.store.db import connect, initialize_database

# Selection caps far below this; the remainder only proves deferral.
OWNER_MESSAGE_LIMIT = 200
_OWNER = "role = 'user' AND kind IS NULL"


@dataclass(frozen=True, slots=True)
class ReflectionCandidate:
    """One quiet conversation, trigger-ready; ``failures`` is per watermark pair."""

    conversation_id: str
    kind: str
    watermark: datetime
    watermark_id: str
    newest_owner_at: datetime
    newest_owner_id: str
    last_message_at: datetime
    failures: int
    failure_examined_through: datetime | None
    failure_examined_through_id: str
    passes_today: int

    def trigger_state(
        self, *, memory_effective: str, in_flight: bool, shutting_down: bool, day_ends_at: datetime
    ) -> TriggerState:
        """This row plus the adapter's live facts, as ``decide`` reads it."""
        return TriggerState(
            kind=self.kind,
            watermark=self.watermark,
            newest_owner_at=self.newest_owner_at,
            last_message_at=self.last_message_at,
            passes_today=self.passes_today,
            failures=self.failures,
            memory_effective=memory_effective,
            in_flight=in_flight,
            shutting_down=shutting_down,
            day_ends_at=day_ends_at,
            watermark_id=self.watermark_id,
            newest_owner_id=self.newest_owner_id,
            failure_examined_through=self.failure_examined_through,
            failure_examined_through_id=self.failure_examined_through_id,
        )


def _moment(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _stamp(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


@dataclass(frozen=True, slots=True)
class MemoryReflectionStore:
    """Watermark, failure and daily-count rows in the one SQLite store."""

    database_path: Path

    def _connect(self) -> sqlite3.Connection:
        initialize_database(self.database_path)
        return connect(self.database_path)

    def candidates(self, now: datetime, day: date) -> tuple[ReflectionCandidate, ...]:
        """Quiet chat/schedule conversations with new owner messages, oldest quiet first."""
        newest = (
            f"(SELECT m.{{col}} FROM messages m WHERE m.conversation_id = c.id"
            f" AND {_OWNER} ORDER BY m.created_at DESC, m.id DESC LIMIT 1)"
        )
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "WITH base AS (SELECT c.id, c.kind,"
                " COALESCE(c.memory_reflected_at, c.created_at) AS wm,"
                " COALESCE(c.memory_reflected_message_id, '') AS wm_id,"
                f" {newest.format(col='created_at')} AS newest_at,"
                f" {newest.format(col='id')} AS newest_id,"
                " (SELECT MAX(m.created_at) FROM messages m"
                " WHERE m.conversation_id = c.id) AS last_at"
                " FROM conversations c WHERE c.kind IN ('chat', 'schedule'))"
                " SELECT b.id, b.kind, b.wm, b.wm_id, b.newest_at, b.newest_id, b.last_at,"
                " COALESCE(f.failures, 0), f.examined_through,"
                " COALESCE(f.examined_through_message_id, ''),"
                " COALESCE((SELECT passes FROM memory_reflection_days WHERE day = ?), 0)"
                " FROM base b LEFT JOIN memory_reflection_failures f"
                " ON f.conversation_id = b.id AND COALESCE(f.watermark, '') = b.wm"
                " AND COALESCE(f.watermark_message_id, '') = b.wm_id"
                " WHERE b.newest_at IS NOT NULL"
                " AND (b.newest_at, COALESCE(b.newest_id, '')) > (b.wm, b.wm_id)"
                " AND b.last_at <= ? ORDER BY b.last_at ASC, b.id ASC",
                (day.isoformat(), _stamp(now - QUIET)),
            ).fetchall()
        return tuple(
            ReflectionCandidate(
                conversation_id=r[0],
                kind=r[1],
                watermark=datetime.fromisoformat(r[2]),
                watermark_id=r[3],
                newest_owner_at=datetime.fromisoformat(r[4]),
                newest_owner_id=r[5] or "",
                last_message_at=datetime.fromisoformat(r[6]),
                failures=r[7],
                failure_examined_through=_moment(r[8]),
                failure_examined_through_id=r[9],
                passes_today=r[10],
            )
            for r in rows
        )

    def owner_messages(
        self, conversation_id: str, watermark: datetime, watermark_id: str
    ) -> tuple[MessageIn, ...]:
        """Owner messages after the watermark pair, oldest first, capped."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT id, text, created_at FROM messages"
                f" WHERE conversation_id = ? AND {_OWNER}"
                " AND (created_at, COALESCE(id, '')) > (?, ?)"
                " ORDER BY created_at ASC, id ASC LIMIT ?",
                (conversation_id, _stamp(watermark), watermark_id, OWNER_MESSAGE_LIMIT),
            ).fetchall()
        return tuple(
            MessageIn(r[0], "user", None, r[1], datetime.fromisoformat(r[2])) for r in rows
        )

    def chat_saved_key_hashes(self, conversation_id: str) -> frozenset[str]:
        """Key hashes this chat's in-run saves committed, by evidence time:
        chat rows carry no conversation id, their evidence is the owner
        message's time. Hashes only; the caller intersects with file keys."""
        with closing(self._connect()) as connection:
            times = {
                datetime.fromisoformat(row[0])
                for row in connection.execute(
                    f"SELECT created_at FROM messages WHERE conversation_id = ? AND {_OWNER}",
                    (conversation_id,),
                )
            }
            return frozenset(
                hashed
                for hashed, evidence in connection.execute(
                    "SELECT key_hash, evidence_at FROM memory_changes"
                    " WHERE state = 'committed' AND actor = 'chat' AND evidence_at IS NOT NULL"
                )
                if datetime.fromisoformat(evidence) in times
            )

    def passes_on(self, day: date) -> int:
        """Passes claimed on one local day; zero when none were."""
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT passes FROM memory_reflection_days WHERE day = ?", (day.isoformat(),)
            ).fetchone()
        return int(row[0]) if row else 0

    def claim_pass(self, day: date, now: datetime) -> bool:
        """Spend one of the day's passes atomically; False at the cap."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "INSERT INTO memory_reflection_days (day, passes, updated_at) VALUES (?, 1, ?)"
                " ON CONFLICT(day) DO UPDATE SET passes = passes + 1,"
                " updated_at = excluded.updated_at WHERE passes < ?",
                (day.isoformat(), _stamp(now), MAX_PASSES_PER_DAY),
            )
            return cursor.rowcount == 1

    def refund_pass(self, day: date, now: datetime) -> None:
        """Give a claimed pass back (launcher refusal), floored at zero."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE memory_reflection_days SET passes = MAX(passes - 1, 0),"
                " updated_at = ? WHERE day = ?",
                (_stamp(now), day.isoformat()),
            )

    def advance_watermark(
        self, conversation_id: str, through: datetime, through_id: str | None
    ) -> None:
        """Move the watermark to an examined pair, clear failures, never regress."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE conversations SET memory_reflected_at = ?,"
                " memory_reflected_message_id = ? WHERE id = ?"
                " AND (COALESCE(memory_reflected_at, created_at),"
                " COALESCE(memory_reflected_message_id, '')) < (?, COALESCE(?, ''))",
                (_stamp(through), through_id, conversation_id, _stamp(through), through_id),
            )
            connection.execute(
                "DELETE FROM memory_reflection_failures WHERE conversation_id = ?",
                (conversation_id,),
            )

    def record_failure(
        self,
        conversation_id: str,
        watermark: datetime,
        watermark_id: str,
        examined_through: datetime | None,
        examined_through_id: str | None,
        now: datetime,
    ) -> int:
        """Count a failed pass against its watermark pair; return the count."""
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO memory_reflection_failures (conversation_id, watermark,"
                " watermark_message_id, examined_through, examined_through_message_id,"
                " failures, last_failed_at) VALUES (?, ?, ?, ?, ?, 1, ?)"
                " ON CONFLICT(conversation_id) DO UPDATE SET"
                " failures = CASE WHEN COALESCE(memory_reflection_failures.watermark, '')"
                " = excluded.watermark"
                " AND COALESCE(memory_reflection_failures.watermark_message_id, '')"
                " = excluded.watermark_message_id"
                " THEN memory_reflection_failures.failures + 1 ELSE 1 END,"
                " watermark = excluded.watermark,"
                " watermark_message_id = excluded.watermark_message_id,"
                " examined_through = excluded.examined_through,"
                " examined_through_message_id = excluded.examined_through_message_id,"
                " last_failed_at = excluded.last_failed_at",
                (
                    conversation_id,
                    _stamp(watermark),
                    watermark_id,
                    _stamp(examined_through) if examined_through else None,
                    examined_through_id,
                    _stamp(now),
                ),
            )
            row = connection.execute(
                "SELECT failures FROM memory_reflection_failures WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            return int(row[0])
