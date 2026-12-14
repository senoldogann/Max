"""The store behind keyed MEMORY.md entries: history rows and tombstones.

Every committed memory change is a row in ``memory_changes``. A write
inserts its rows ``pending`` with the file hash before and after,
replaces the file atomically, then marks the batch ``committed``. A
crash in between leaves pending rows that reconcile settles against the
file: the after-hash on disk commits the batch, the before-hash drops
it, and a file matching no hash in the pending chain (an outside edit)
wins as it is, with the dropped ops reported by kind and key, never by
text. A dropped forget still blanks its key's history up to the forget.

A forget writes its own ``memory_tombstones`` row, pending with its
batch, and blanks the forgotten text out of committed history up to the
forget. One row per forget, never overwritten, so a crashed second
forget cannot take the first tombstone with it. The row keeps the
forgotten text's hash: the same fact cannot return under a different
key on evidence older than the forget, and only an owner quote sent
after the forget lifts it. A lift is recorded as an ``undo`` row in the
lifting batch, carrying the text hash only when that text itself was
re-stated. Blanking runs under ``secure_delete`` and the WAL is
checkpoint-truncated after a blanking commit.
"""

import logging
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from maxd.memory.entries import KeyRecord, OwnerMessage, Row, key_hash
from maxd.memory.entry_content import text_hash

__all__ = ["DroppedPending", "MemoryHistoryStore", "Tombstone", "text_hash"]
from maxd.store.db import connect, initialize_database

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class DroppedPending:
    """One pending op dropped because the file matched neither hash.

    ``key_hash`` is the store's name for the key; the caller may map it
    back to the readable key when the file still carries that entry.
    """

    kind: str
    key_hash: str


@dataclass(frozen=True, slots=True)
class Tombstone:
    key_hash: str
    kind: str
    text_hash: str | None
    forgotten_at: datetime


def _moment(value: str) -> datetime:
    return datetime.fromisoformat(value)


class MemoryHistoryStore:
    """History and tombstone rows in the one SQLite store."""

    def __init__(self, database_path: Path) -> None:
        self._path = database_path

    def _connect(self) -> sqlite3.Connection:
        initialize_database(self._path)
        connection = connect(self._path)
        # Blanking must overwrite, not just unlink pages: the forgotten
        # text may not stay readable in free pages or the WAL.
        _ = connection.execute("PRAGMA secure_delete = ON")
        return connection

    def key_state(self) -> dict[str, KeyRecord]:
        """Per key hash: last committed change and the newest tombstone
        row, which decides the key (forget blocks, undo frees)."""
        state: dict[str, KeyRecord] = {}
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT key_hash, MAX(created_at) FROM memory_changes"
                " WHERE state = 'committed' GROUP BY key_hash"
            ).fetchall()
            for hashed, last in rows:
                state[hashed] = KeyRecord(last_change_at=_moment(last))
            for hashed, kind, forgotten in connection.execute(
                "SELECT key_hash, kind, forgotten_at FROM memory_tombstones"
                " WHERE state = 'committed' ORDER BY id"
            ).fetchall():
                prior = state.get(hashed, KeyRecord())
                state[hashed] = KeyRecord(
                    last_change_at=prior.last_change_at,
                    tombstone_kind=kind,
                    forgotten_at=_moment(forgotten),
                )
        return state

    def tombstones(self) -> tuple[Tombstone, ...]:
        """The active forgets: committed, and not lifted for their text.

        A forget is lifted only by a later undo row for the same key
        carrying the same text hash (the owner re-stated that text
        after the forget). An undo with no text hash freed the key for
        a different fact and leaves this text blocked.
        """
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT key_hash, kind, text_hash, forgotten_at FROM memory_tombstones"
                " WHERE state = 'committed' ORDER BY id"
            ).fetchall()
        active: list[Tombstone] = []
        for hashed, kind, hashed_text, forgotten in rows:
            if kind == "forget":
                active.append(Tombstone(hashed, kind, hashed_text, _moment(forgotten)))
            elif hashed_text is not None:
                active = [
                    stone
                    for stone in active
                    if not (stone.key_hash == hashed and stone.text_hash == hashed_text)
                ]
        return tuple(active)

    def owner_messages(self, conversation_id: str) -> tuple[OwnerMessage, ...]:
        """This chat's owner messages, oldest first, for evidence and quotes."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT text, created_at FROM messages"
                " WHERE conversation_id = ? AND role = 'user' ORDER BY created_at, id",
                (conversation_id,),
            ).fetchall()
        return tuple((text, _moment(created)) for text, created in rows)

    def insert_pending(
        self,
        batch_id: str,
        actor: str,
        rows: tuple[Row, ...],
        evidences: dict[int, datetime | None],
        lifts: tuple[tuple[str, str | None], ...],
        file_before: str,
        file_after: str,
        now: datetime,
    ) -> None:
        """The batch's rows, pending, before the file replace.

        ``lifts`` are the tombstones this batch lifts, as (key hash,
        text hash or None for a key-only lift); each becomes a pending
        ``undo`` row in the same batch, so a crash settles it with the
        write that earned it. A forget row inserts its own tombstone;
        committed rows are never overwritten.
        """
        stamp = now.astimezone(UTC).isoformat()
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            for row in rows:
                moment = evidences[row.index]
                connection.execute(
                    "INSERT INTO memory_changes (batch_id, state, actor, op, key_hash,"
                    " section, section_before, before_text, after_text, source, reason,"
                    " evidence_at, file_before_sha256, file_after_sha256, created_at)"
                    " VALUES (?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        batch_id,
                        actor,
                        row.op,
                        key_hash(row.key),
                        row.section,
                        row.section_before,
                        row.before,
                        row.after,
                        row.source,
                        row.reason,
                        moment.astimezone(UTC).isoformat() if moment else None,
                        file_before,
                        file_after,
                        stamp,
                    ),
                )
                if row.op == "remove" and row.reason == "forget":
                    self._insert_stone(
                        connection,
                        batch_id,
                        "forget",
                        key_hash(row.key),
                        text_hash(row.before) if row.before else None,
                        stamp,
                    )
            for hashed, hashed_text in lifts:
                self._insert_stone(connection, batch_id, "undo", hashed, hashed_text, stamp)

    @staticmethod
    def _insert_stone(
        connection: sqlite3.Connection,
        batch_id: str,
        kind: str,
        hashed: str,
        hashed_text: str | None,
        stamp: str,
    ) -> None:
        connection.execute(
            "INSERT INTO memory_tombstones"
            " (key_hash, kind, text_hash, state, batch_id, forgotten_at)"
            " VALUES (?, ?, ?, 'pending', ?, ?)",
            (hashed, kind, hashed_text, batch_id, stamp),
        )

    def insert_textless_pending(
        self,
        batch_id: str,
        actor: str,
        op: str,
        key: str,
        file_before: str,
        file_after: str,
        now: datetime,
    ) -> None:
        """One text-less pending row: an owner save or a tidy rewrite,
        settled by its file hashes, carrying no copy of replaced text."""
        stamp = now.astimezone(UTC).isoformat()
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO memory_changes (batch_id, state, actor, op, key_hash,"
                " file_before_sha256, file_after_sha256, created_at)"
                " VALUES (?, 'pending', ?, ?, ?, ?, ?, ?)",
                (batch_id, actor, op, key_hash(key), file_before, file_after, stamp),
            )

    def commit_batch(self, batch_id: str, now: datetime) -> None:
        """Mark a batch committed and blank forgotten text from history.

        Raises ``sqlite3.OperationalError`` on a busy database; the caller
        decides whether that may fail the write (after the replace, it may
        not: reconcile commits the batch later).
        """
        stamp = now.astimezone(UTC).isoformat()
        with closing(self._connect()) as connection:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                blanked = self._commit(connection, (batch_id,), stamp)
            if blanked:
                self._checkpoint(connection)

    def _commit(
        self, connection: sqlite3.Connection, batch_ids: tuple[str, ...], stamp: str
    ) -> bool:
        """Commit batches and blank each forget's text up to its forget;
        later rows keep their text. Returns whether anything blanked."""
        marks = ",".join("?" * len(batch_ids))
        connection.execute(
            f"UPDATE memory_changes SET state = 'committed', committed_at = ?"
            f" WHERE batch_id IN ({marks})",
            (stamp, *batch_ids),
        )
        connection.execute(
            f"UPDATE memory_tombstones SET state = 'committed' WHERE batch_id IN ({marks})",
            batch_ids,
        )
        forgotten = connection.execute(
            "SELECT key_hash, forgotten_at FROM memory_tombstones"
            " WHERE state = 'committed' AND kind = 'forget'"
        ).fetchall()
        blanked = False
        for hashed, forgotten_at in forgotten:
            cursor = connection.execute(
                "UPDATE memory_changes SET before_text = NULL, after_text = NULL"
                " WHERE key_hash = ? AND state = 'committed'"
                " AND created_at <= ? AND (before_text IS NOT NULL OR after_text IS NOT NULL)",
                (hashed, forgotten_at),
            )
            blanked = blanked or cursor.rowcount > 0
        return blanked

    def _checkpoint(self, connection: sqlite3.Connection) -> None:
        """Truncate the WAL after a blanking commit, retrying while a
        reader holds it, then warn; the next blanking commit retries."""
        for attempt in range(20):
            try:
                row = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            except sqlite3.OperationalError:
                row = (1,)
            if row is not None and row[0] == 0:
                return
            if attempt < 19:
                time.sleep(0.025)
        _LOG.warning("memory_history_checkpoint_busy")

    def reconcile(
        self, memory_sha256: str, soul_sha256: str, now: datetime
    ) -> tuple[DroppedPending, ...]:
        """Settle pending batches against the file hashes on disk.

        Walks each file's pending chain in order: batches whose after-hash
        the file has reached commit, the rest drop. A file matching no hash
        in its chain drops the whole chain; the file is the truth either
        way. Returns the ops dropped for matching neither hash (an outside
        edit), for the caller to log; a plain crash-before-replace drop,
        where the file still carries a chain hash, returns nothing. A
        dropped forget still blanks its key's committed history text up
        to the forget, and never touches a committed tombstone row.
        """
        stamp = now.astimezone(UTC).isoformat()
        with closing(self._connect()) as connection:
            blanked = False
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                pending = connection.execute(
                    "SELECT batch_id, file_before_sha256, file_after_sha256, op, key_hash, reason"
                    " FROM memory_changes WHERE state = 'pending' ORDER BY id"
                ).fetchall()
                rows_by_batch: dict[str, list[tuple[str, str, str | None]]] = {}
                by_file: dict[str, list[tuple[str, str, str]]] = {"memory": [], "soul": []}
                for batch_id, before, after, op, hashed, reason in pending:
                    if batch_id not in rows_by_batch:
                        rows_by_batch[batch_id] = []
                        file = (
                            "soul"
                            if op == "owner_save" and hashed == key_hash("soul")
                            else "memory"
                        )
                        by_file[file].append((batch_id, before, after))
                    rows_by_batch[batch_id].append((op, hashed, reason))
                commit: list[str] = []
                drop: list[str] = []
                unmatched: list[DroppedPending] = []
                for file, chain in by_file.items():
                    on_disk = soul_sha256 if file == "soul" else memory_sha256
                    settled = self._settled(chain, on_disk)
                    commit.extend(settled)
                    dropped = [b for b, _, _ in chain if b not in settled]
                    drop.extend(dropped)
                    hashes = {hashed for _, before, after in chain for hashed in (before, after)}
                    if dropped and on_disk not in hashes:
                        unmatched.extend(
                            DroppedPending(op, hashed)
                            for batch_id in dropped
                            for op, hashed, _ in rows_by_batch[batch_id]
                        )
                if commit:
                    blanked = self._commit(connection, tuple(commit), stamp)
                if drop:
                    blanked = self._drop_batches(connection, drop) or blanked
            if blanked:
                self._checkpoint(connection)
            return tuple(unmatched)

    @staticmethod
    def _drop_batches(connection: sqlite3.Connection, drop: list[str]) -> bool:
        """Delete dropped pending batches, blanking dropped forgets first.

        A dropped forget still blanks its key's committed history text
        up to the forget: blanking only removes data, and the forgotten
        text must not stay readable just because the file won. Only the
        dropped batches' own pending tombstone rows are deleted; a
        committed tombstone from an earlier forget is never touched.
        Returns whether anything was blanked.
        """
        marks = ",".join("?" * len(drop))
        forgotten = connection.execute(
            f"SELECT key_hash, forgotten_at FROM memory_tombstones"
            f" WHERE batch_id IN ({marks}) AND state = 'pending' AND kind = 'forget'",
            drop,
        ).fetchall()
        for hashed, forgotten_at in forgotten:
            connection.execute(
                "UPDATE memory_changes SET before_text = NULL, after_text = NULL"
                " WHERE key_hash = ? AND state = 'committed' AND created_at <= ?",
                (hashed, forgotten_at),
            )
        connection.execute(f"DELETE FROM memory_changes WHERE batch_id IN ({marks})", drop)
        connection.execute(
            f"DELETE FROM memory_tombstones WHERE batch_id IN ({marks}) AND state = 'pending'",
            drop,
        )
        return bool(forgotten)

    @staticmethod
    def _settled(chain: list[tuple[str, str, str]], on_disk: str) -> list[str]:
        """The chain prefix the file on disk proves landed, if any."""
        if not chain or on_disk == chain[0][1]:
            return []
        settled: list[str] = []
        expected = chain[0][1]
        for batch_id, before, after in chain:
            if before != expected:
                return []
            settled.append(batch_id)
            expected = after
            if on_disk == after:
                return settled
        return []
