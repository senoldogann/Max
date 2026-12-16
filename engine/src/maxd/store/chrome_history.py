"""Searching the imported Chrome history snapshot (task 679).

The rows task 678 imported, read back for the ``history_search`` tool.
The consent tick governs the read as it governed the import: with the
tick off (or never turned on) no row is read at all, so turning it off
stops the tool even though the snapshot stays until task 680 deletes
it. Nothing here logs a title, an address or the query.
"""

from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from maxd.store.db import connect, initialize_database

#: The most rows one search returns (task 679).
HISTORY_SEARCH_LIMIT = 20
_MAX_TERMS = 8


@dataclass(frozen=True, slots=True)
class HistoryRow:
    url: str
    title: str
    last_visited_at: str
    visit_count: int


@dataclass(frozen=True, slots=True)
class HistorySearch:
    consent: bool
    rows: tuple[HistoryRow, ...]


def _like(term: str) -> str:
    """``term`` as a literal LIKE pattern: its wildcards match themselves."""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_history(database_path: Path, query: str) -> HistorySearch:
    """At most 20 imported rows matching every term of ``query`` in the
    title or the address, newest visit first; an empty query lists the
    most recent rows. No consent, no rows."""
    initialize_database(database_path)
    with closing(connect(database_path)) as connection:
        consent = connection.execute(
            "SELECT enabled FROM chrome_history_consent WHERE id = 1"
        ).fetchone()
        if not consent or not consent[0]:
            return HistorySearch(consent=False, rows=())
        terms = query.split()[:_MAX_TERMS]
        where = " AND ".join("(title LIKE ? ESCAPE '\\' OR url LIKE ? ESCAPE '\\')" for _ in terms)
        params: list[object] = []
        for term in terms:
            params.extend((_like(term), _like(term)))
        sql = (
            "SELECT url, title, last_visited_at, visit_count FROM chrome_history"
            + (f" WHERE {where}" if where else "")
            + " ORDER BY last_visited_at DESC LIMIT ?"
        )
        params.append(HISTORY_SEARCH_LIMIT)
        found = connection.execute(sql, params).fetchall()
    rows = tuple(
        HistoryRow(url=row[0], title=row[1], last_visited_at=row[2], visit_count=row[3])
        for row in found
    )
    return HistorySearch(consent=True, rows=rows)


__all__ = ["HISTORY_SEARCH_LIMIT", "HistoryRow", "HistorySearch", "search_history"]
