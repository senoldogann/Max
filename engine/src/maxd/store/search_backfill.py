"""Fold stored titles and messages for search once, inside migration 15.

SQLite cannot casefold like Python, so the migration that adds the
folded columns fills them here, in the migration's own transaction.
Rows are read in rowid batches so a large store never holds every
message body in memory at once.
"""

import sqlite3
from typing import cast

from maxd.store.conversation_text import search_keys

_BATCH = 2_000


def _backfill(connection: sqlite3.Connection, select: str, update: str) -> None:
    last = 0
    while True:
        rows = cast(
            "list[tuple[int, str]]",
            connection.execute(select, (last, _BATCH)).fetchall(),
        )
        if not rows:
            return
        connection.executemany(update, [(*search_keys(text), rowid) for rowid, text in rows])
        last = rows[-1][0]


def backfill_search_text(connection: sqlite3.Connection) -> None:
    """Fill the folded search columns of every titled chat and every message."""
    _backfill(
        connection,
        "SELECT rowid, title FROM conversations WHERE rowid > ? AND title IS NOT NULL"
        " ORDER BY rowid LIMIT ?",
        "UPDATE conversations SET title_search = ?, title_search_tr = ? WHERE rowid = ?",
    )
    _backfill(
        connection,
        "SELECT rowid, text FROM messages WHERE rowid > ? ORDER BY rowid LIMIT ?",
        "UPDATE messages SET search_text = ?, search_text_tr = ? WHERE rowid = ?",
    )
