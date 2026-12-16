"""Task 211: daily Idea preferences and first unanswered delivery."""

SQL = """
ALTER TABLE idea_pushes ADD COLUMN claimed_at TEXT;
ALTER TABLE idea_pushes ADD COLUMN accepted_at TEXT;
CREATE TABLE idea_push_settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER CHECK (enabled IN (0, 1)),
    responded_at TEXT,
    unanswered_at TEXT
);
"""
