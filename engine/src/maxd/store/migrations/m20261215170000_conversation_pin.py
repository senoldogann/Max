"""Store pinned conversations (task 462)."""

SQL = """
    ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0
        CHECK (pinned IN (0, 1));
    """
