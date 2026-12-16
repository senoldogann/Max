"""Blanking forgotten text out of committed and proposed memory history.

A forget blanks every committed row of its key up to the forget, and
every committed row up to the forget whose before or after text is the
forgotten text (by :func:`text_hash`) under any other key: a removed
duplicate, an old update's before text, an outdated removal (task 543
review, round 2). A ``key_only`` forget, whose text another live entry
still held when it landed, blanks its own key's rows alone: the other
key was never forgotten, so its history keeps its text (task 543
review, round 3). Later rows keep their text. The match is computed in
Python over the candidate rows; the update runs in the caller's
transaction, under ``secure_delete``.
"""

import logging
import sqlite3
import time
from collections.abc import Iterable
from dataclasses import dataclass

from maxd.memory.entry_content import text_hash

_LOG = logging.getLogger("maxd.store.memory_history")


@dataclass(frozen=True, slots=True)
class ForgetMark:
    """One forget to blank for: its key hash, text hash, stamp, and
    whether it blanks by its key alone."""

    key_hash: str
    text_hash: str | None
    forgotten_at: str
    key_only: bool = False


def mark_of(row: tuple[str, str | None, str, int]) -> ForgetMark:
    """A tombstone row (key hash, text hash, stamp, key_only) as a mark."""
    return ForgetMark(row[0], row[1], row[2], bool(row[3]))


@dataclass(frozen=True, slots=True)
class HistoryText:
    """One committed row carrying text, as blanking sees it."""

    row_id: int
    key_hash: str
    before_text: str | None
    after_text: str | None
    created_at: str


def _texts_hashes(row: HistoryText) -> set[str]:
    # A merge row's before text is the replaced texts, one per line.
    texts = [t for t in (row.before_text, row.after_text) if t]
    return {text_hash(part) for text in texts for part in (text, *text.split("\n"))}


def rows_to_blank(rows: Iterable[HistoryText], marks: Iterable[ForgetMark]) -> tuple[int, ...]:
    """The ids of ``rows`` a forget in ``marks`` must blank."""
    marks = tuple(marks)
    chosen: list[int] = []
    for row in rows:
        hashes = _texts_hashes(row)
        for mark in marks:
            if row.created_at > mark.forgotten_at:
                continue
            by_text = not mark.key_only and mark.text_hash and mark.text_hash in hashes
            if row.key_hash == mark.key_hash or by_text:
                chosen.append(row.row_id)
                break
    return tuple(chosen)


def blank_forgotten(connection: sqlite3.Connection, marks: Iterable[ForgetMark]) -> bool:
    """Blank committed and proposed history for ``marks``; whether anything blanked.

    A proposed row (task 544 shadow) may sit indefinitely carrying the
    forgotten text, its key, why and quote, so the forget reaches it
    in the same pass; pending rows settle through reconcile instead.
    """
    marks = tuple(marks)
    if not marks:
        return False
    newest = max(mark.forgotten_at for mark in marks)
    rows = [
        HistoryText(*row)
        for row in connection.execute(
            "SELECT id, key_hash, before_text, after_text, created_at FROM memory_changes"
            " WHERE state IN ('committed', 'proposed') AND created_at <= ?"
            " AND (before_text IS NOT NULL OR after_text IS NOT NULL)",
            (newest,),
        ).fetchall()
    ]
    ids = rows_to_blank(rows, marks)
    for row_id in ids:
        connection.execute(
            "UPDATE memory_changes SET before_text = NULL, after_text = NULL,"
            " entry_key = NULL, why = NULL, quote = NULL WHERE id = ?",
            (row_id,),
        )
    return bool(ids)


def checkpoint(connection: sqlite3.Connection) -> None:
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
