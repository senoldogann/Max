"""Task 546 slice 1: persisted state of the keyed memory review pass.

The review pass keeps its cooldown and daily cap across restarts: one state
row (the last finish, and the loose-line fingerprint already reviewed) and
one row per local day counting passes started. Dormant: no trigger reads
them yet and the tidy still runs.

The state row is seeded with the last memory tidy finish, the same match
``latest_tidy_finish`` makes (the engine conversation's title_kind,
unscheduled runs only), so the cooldown the tidy owed survives the switch to
review; with no tidy history it seeds NULL and no cooldown is owed. That seed
is only a snapshot at install time and goes stale: the tidy keeps finishing
until the trigger slice wires the review in, so that slice must refresh
last_finished_at to max(state.last_finished_at, latest_tidy_finish) at wiring
or its first decision, never moving the cooldown backwards.

Erasing the owner data deletes the state row outright (it is in
ERASE_TABLES), so the state accessor must re-create it with
INSERT OR IGNORE (1, NULL, NULL) on read/reserve instead of assuming the
seeded singleton row is still there.
"""

SQL = """
CREATE TABLE memory_review_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_finished_at TEXT,
    loose_fingerprint TEXT
);
INSERT INTO memory_review_state (id, last_finished_at, loose_fingerprint)
SELECT 1, (
    SELECT MAX(r.finished_at) FROM runs r
    JOIN conversations c ON c.id = r.conversation_id
    WHERE c.title_kind = 'memory_tidy' AND r.schedule_id IS NULL
        AND r.finished_at IS NOT NULL
), NULL;
CREATE TABLE memory_review_days (
    day TEXT PRIMARY KEY NOT NULL,
    passes INTEGER NOT NULL DEFAULT 0 CHECK (passes >= 0),
    updated_at TEXT NOT NULL
);
"""
