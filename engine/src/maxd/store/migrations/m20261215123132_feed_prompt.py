"""Task 659: the owner's feed prompt and the ``feed`` flag on Generate runs.

``feed_state`` is one singleton row, like ``scheduler_state`` (no row = no
prompt yet). ``runs.feed`` marks a Generate run, listed beside scheduled
runs without a schedule id. Additive only.
"""

SQL = """
CREATE TABLE feed_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    prompt TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
ALTER TABLE runs ADD COLUMN feed INTEGER NOT NULL DEFAULT 0
    CHECK (feed IN (0, 1));
"""
