"""Committing and reconciling pending memory history batches."""

import sqlite3
from dataclasses import dataclass

from maxd.memory.entries import key_hash
from maxd.store.memory_blanking import blank_forgotten, checkpoint, mark_of


@dataclass(frozen=True, slots=True)
class DroppedPending:
    """One pending op dropped because the file matched neither hash.

    ``key_hash`` is the store's name for the key; the caller may map it
    back to the readable key when the file still carries that entry.
    """

    kind: str
    key_hash: str


def commit_batches(connection: sqlite3.Connection, batch_ids: tuple[str, ...], stamp: str) -> bool:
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


def reconcile_pending(
    connection: sqlite3.Connection, on_disk: dict[str, str], stamp: str
) -> tuple[DroppedPending, ...]:
    """Settle pending batches against each file's hash on disk."""
    blanked = False
    with connection:
        connection.execute("BEGIN IMMEDIATE")
        pending = connection.execute(
            "SELECT batch_id, file_before_sha256, file_after_sha256, op, key_hash, reason"
            " FROM memory_changes WHERE state = 'pending' ORDER BY id"
        ).fetchall()
        rows_by_batch: dict[str, list[tuple[str, str, str | None]]] = {}
        by_file: dict[str, list[tuple[str, str, str]]] = {file: [] for file in on_disk}
        # An owner save names its file by key hash; every other batch is MEMORY.md.
        saved = {key_hash(file): file for file in on_disk}
        for batch_id, before, after, op, hashed, reason in pending:
            if batch_id not in rows_by_batch:
                rows_by_batch[batch_id] = []
                file = saved.get(hashed, "memory") if op == "owner_save" else "memory"
                by_file[file].append((batch_id, before, after))
            rows_by_batch[batch_id].append((op, hashed, reason))
        commit: list[str] = []
        drop: list[str] = []
        unmatched: list[DroppedPending] = []
        for file, chain in by_file.items():
            settled = settled_batches(chain, on_disk[file])
            commit.extend(settled)
            dropped = [b for b, _, _ in chain if b not in settled]
            drop.extend(dropped)
            hashes = {hashed for _, before, after in chain for hashed in (before, after)}
            if dropped and on_disk[file] not in hashes:
                unmatched.extend(
                    DroppedPending(op, hashed)
                    for batch_id in dropped
                    for op, hashed, _ in rows_by_batch[batch_id]
                )
        if commit:
            blanked = commit_batches(connection, tuple(commit), stamp)
        if drop:
            blanked = drop_batches(connection, drop) or blanked
    if blanked:
        checkpoint(connection)
    return tuple(unmatched)


def drop_batches(connection: sqlite3.Connection, drop: list[str]) -> bool:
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


def settled_batches(chain: list[tuple[str, str, str]], on_disk: str) -> list[str]:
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
