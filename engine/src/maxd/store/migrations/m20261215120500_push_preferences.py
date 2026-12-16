"""Task 334: which pushes the owner wants, one row per kind.

A missing row means on, so a database written before this table pushes as
it did. The kinds are the four switches the apps show and the notifier
asks about; additive.
"""

SQL = """
CREATE TABLE push_preferences (
    kind TEXT PRIMARY KEY NOT NULL
        CHECK (kind IN ('approval', 'finished', 'blocked', 'question')),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL
)
"""
