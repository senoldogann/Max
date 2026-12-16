"""Task 617: Live Activity tokens for a running task.

The push-to-start token a phone uploads apart from its alert token, and one
row per activity the phone started, holding the token its updates and end go
to. Tokens only, never run text. Additive only.
"""

SQL = """
ALTER TABLE devices ADD COLUMN live_activity_start_token TEXT;
ALTER TABLE devices ADD COLUMN live_activity_environment TEXT;
CREATE TABLE live_activities (
    device_id INTEGER NOT NULL REFERENCES devices(id),
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    update_token TEXT NOT NULL,
    environment TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (device_id, run_id)
);
"""
