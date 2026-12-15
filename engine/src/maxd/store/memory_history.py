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
batch, and blanks the forgotten text out of committed history up to
the forget (see ``memory_blanking``). One row per forget, never
overwritten, so a crashed second forget cannot take the first with it.
The row keeps the text's hash: the same fact cannot return under
another key on evidence older than the forget; only an owner quote sent
after the forget lifts it, recorded as an ``undo`` row in the lifting
batch. Blanking runs under ``secure_delete``, then a WAL truncate.
"""

import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from maxd.memory.entries import KeyRecord, OwnerMessage, Row, key_hash
from maxd.memory.entry_content import text_hash

__all__ = ["ChangeRow", "DroppedPending", "MemoryHistoryStore", "Tombstone", "text_hash"]
from maxd.store.db import connect, initialize_database
from maxd.store.memory_blanking import blank_forgotten, checkpoint, mark_of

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
class ChangeRow:
    """One committed MEMORY.md change, for the Recent changes list.

    A forgotten entry's texts are blanked to None by the forget, so a
    remove with reason ``forget`` carries no text. An owner save and a
    tidy rewrite are text-less rows (op ``owner_save`` / ``tidy``).
    """

    id: int
    actor: str
    op: str
    section: str | None
    section_before: str | None
    before_text: str | None
    after_text: str | None
    source: str | None
    reason: str | None
    created_at: datetime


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
        """Per key hash: the newest committed evidence time and the
        newest tombstone row, which decides the key (forget blocks, undo
        frees). Evidence, not the write's wall-clock time: an op in the
        same turn carries the same owner message's time and is not stale.
        """
        state: dict[str, KeyRecord] = {}
        with closing(self._connect()) as connection:
            for hashed, evidence in connection.execute(
                "SELECT key_hash, evidence_at FROM memory_changes"
                " WHERE state = 'committed' AND evidence_at IS NOT NULL"
            ).fetchall():
                moment = _moment(evidence)
                prior = state.get(hashed)
                if (
                    prior is None
                    or prior.last_evidence_at is None
                    or moment > prior.last_evidence_at
                ):
                    state[hashed] = KeyRecord(last_evidence_at=moment)
            for hashed, kind, forgotten in connection.execute(
                "SELECT key_hash, kind, forgotten_at FROM memory_tombstones"
                " WHERE state = 'committed' ORDER BY id"
            ).fetchall():
                prior = state.get(hashed, KeyRecord())
                state[hashed] = KeyRecord(
                    last_evidence_at=prior.last_evidence_at,
                    tombstone_kind=kind,
                    forgotten_at=_moment(forgotten),
                )
        return state

    def recent_changes(
        self, limit: int, before_id: int | None
    ) -> tuple[tuple[ChangeRow, ...], int | None]:
        """Committed MEMORY.md changes, newest first, one page.

        ``before_id`` pages backwards: only rows older than it. The
        second value is the cursor for the next page, or None at the
        end. Pending rows never show: they are a crash window, not a
        change that landed. A SOUL.md owner save is not a MEMORY.md
        change and stays out.
        """
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT id, actor, op, section, section_before, before_text,"
                " after_text, source, reason, created_at FROM memory_changes"
                " WHERE state = 'committed'"
                " AND NOT (op = 'owner_save' AND key_hash = ?)"
                " AND (? IS NULL OR id < ?)"
                " ORDER BY id DESC LIMIT ?",
                (key_hash("soul"), before_id, before_id, limit + 1),
            ).fetchall()
        page = rows[:limit]
        changes = tuple(
            ChangeRow(
                id=row[0],
                actor=row[1],
                op=row[2],
                section=row[3],
                section_before=row[4],
                before_text=row[5],
                after_text=row[6],
                source=row[7],
                reason=row[8],
                created_at=_moment(row[9]),
            )
            for row in page
        )
        next_before = page[-1][0] if len(rows) > limit and page else None
        return changes, next_before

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

    def key_texts(self, key: str) -> tuple[str, ...]:
        """Every text history still holds for ``key``: each committed
        version before and after, a merge's replaced texts one by one.
        A forget scrubs all of them out of the backups."""
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT before_text, after_text FROM memory_changes"
                " WHERE key_hash = ? AND state = 'committed'",
                (key_hash(key),),
            ).fetchall()
        texts = {
            part.strip()
            for row in rows
            for text in row
            if text
            for part in str(text).split("\n")
            if part.strip()
        }
        return tuple(sorted(texts))

    def owner_messages(self, conversation_id: str) -> tuple[OwnerMessage, ...]:
        """Owner-authored messages only, oldest first, for evidence and quotes.

        Scheduled turns (including hooks) use the user role for provider
        compatibility, not authorship. Older schedule prompts lacked a
        kind and run link, but share the scheduled run's exact timestamp.
        """
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT m.text, m.created_at FROM messages m"
                " JOIN conversations c ON c.id = m.conversation_id"
                " WHERE m.conversation_id = ? AND m.role = 'user'"
                " AND m.kind IS NULL AND m.origin IS NULL AND c.kind != 'engine'"
                " AND NOT EXISTS (SELECT 1 FROM runs r"
                "   WHERE r.conversation_id = m.conversation_id AND r.schedule_id IS NOT NULL"
                "   AND (r.id = m.run_id OR (m.run_id IS NULL AND r.created_at = m.created_at)))"
                " ORDER BY m.created_at, m.id",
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
        live_texts: frozenset[str] = frozenset(),
    ) -> None:
        """The batch's rows, pending, before the file replace.

        ``lifts`` are the tombstones this batch lifts, as (key hash,
        text hash or None for a key-only lift); each becomes a pending
        ``undo`` row in the same batch, so a crash settles it with the
        write that earned it. A forget inserts its tombstone, ``key_only``
        when the file keeps its text (``live_texts``, text hashes).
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
                    hashed_text = text_hash(row.before) if row.before else None
                    self._insert_stone(
                        connection,
                        batch_id,
                        "forget",
                        key_hash(row.key),
                        hashed_text,
                        stamp,
                        key_only=hashed_text in live_texts,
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
        *,
        key_only: bool = False,
    ) -> None:
        connection.execute(
            "INSERT INTO memory_tombstones"
            " (key_hash, kind, text_hash, key_only, state, batch_id, forgotten_at)"
            " VALUES (?, ?, ?, ?, 'pending', ?, ?)",
            (hashed, kind, hashed_text, int(key_only), batch_id, stamp),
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
                checkpoint(connection)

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
            "SELECT key_hash, text_hash, forgotten_at, key_only FROM memory_tombstones"
            " WHERE state = 'committed' AND kind = 'forget'"
        ).fetchall()
        return blank_forgotten(connection, (mark_of(row) for row in forgotten))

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
                checkpoint(connection)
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
            f"SELECT key_hash, text_hash, forgotten_at, key_only FROM memory_tombstones"
            f" WHERE batch_id IN ({marks}) AND state = 'pending' AND kind = 'forget'",
            drop,
        ).fetchall()
        _ = blank_forgotten(connection, (mark_of(row) for row in forgotten))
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
