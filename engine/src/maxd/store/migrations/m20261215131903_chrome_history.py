"""Imported Chrome history rows (task 678).

The snapshot the history import replaces wholesale: one row per page,
address already stripped of its query string and fragment. Plain rows
in the engine store, never the vault; the design is
``docs/architecture/chrome-history.md``.
"""

SQL = """
CREATE TABLE chrome_history (
    id INTEGER PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    last_visited_at TEXT NOT NULL,
    visit_count INTEGER NOT NULL,
    imported_at TEXT NOT NULL,
    source_profile TEXT NOT NULL
);
CREATE INDEX chrome_history_last_visited ON chrome_history (last_visited_at DESC);
"""
