"""Task 800: retain a spent retry when its cancellation came from the owner."""

SQL = """
CREATE TABLE run_resumes_new (
        original_run_id TEXT PRIMARY KEY REFERENCES runs(id),
        new_run_id TEXT UNIQUE REFERENCES runs(id),
        kind TEXT NOT NULL CHECK (kind IN ('manual', 'scheduled_retry')),
        note TEXT NOT NULL,
        due_at TEXT,
        created_at TEXT NOT NULL,
        skipped TEXT CHECK (skipped IN ('chat_moved_on', 'owner_stopped'))
    );
INSERT INTO run_resumes_new (
    original_run_id, new_run_id, kind, note, due_at, created_at, skipped
)
SELECT original_run_id, new_run_id, kind, note, due_at, created_at, skipped
FROM run_resumes;
DROP TABLE run_resumes;
ALTER TABLE run_resumes_new RENAME TO run_resumes;
"""
