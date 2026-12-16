"""Task 544: shadow reflection recording. Reflection ships in shadow
mode: an accepted op is recorded as a ``memory_changes`` row in state
``proposed`` and MEMORY.md is not written, so what reflection would
have stored can be measured before the replay gate lets it write.
``proposed`` widens the state CHECK, which SQLite can only do by
rebuilding the table; every column, row and rowid is preserved, both
indexes are recreated, and existing rows keep NULL in the new columns.
A proposed row also carries the chat it came from (``conversation_id``,
cascading with the chat so its quote and text die with it), the
readable ``entry_key``, the ``why`` and the verbatim ``quote`` — the
checker already refuses a secret, PII, a contact value, a tag or
invisible characters in any of the three, and a later promotion
re-validates from them. ``reason`` stays NULL: it names a remove's
grounds, and the why is not one. Both file hashes carry the current
file's hash, pinning the judged snapshot; ``key_state`` and reconcile
read only committed and pending rows, so a proposed row is invisible
to both. The captures table records every shadow pass per chat —
proposed and accepted counts, empty passes included — so the capture
rate (accepted per pass) and checker acceptance rate survive a restart.
"""

SQL = """
CREATE TABLE memory_changes_new (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending', 'committed', 'proposed')),
    actor TEXT NOT NULL,
    op TEXT NOT NULL,
    key_hash TEXT NOT NULL,
    section TEXT,
    section_before TEXT,
    before_text TEXT,
    after_text TEXT,
    source TEXT,
    reason TEXT,
    evidence_at TEXT,
    file_before_sha256 TEXT NOT NULL,
    file_after_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    committed_at TEXT,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE CASCADE,
    entry_key TEXT,
    why TEXT,
    quote TEXT
);
INSERT INTO memory_changes_new (
    id, batch_id, state, actor, op, key_hash, section, section_before,
    before_text, after_text, source, reason, evidence_at,
    file_before_sha256, file_after_sha256, created_at, committed_at
)
SELECT id, batch_id, state, actor, op, key_hash, section, section_before,
    before_text, after_text, source, reason, evidence_at,
    file_before_sha256, file_after_sha256, created_at, committed_at
FROM memory_changes;
DROP TABLE memory_changes;
ALTER TABLE memory_changes_new RENAME TO memory_changes;
CREATE INDEX memory_changes_state ON memory_changes(state, id);
CREATE INDEX memory_changes_key ON memory_changes(key_hash, id);
CREATE TABLE memory_reflection_captures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL
        REFERENCES conversations(id) ON DELETE CASCADE,
    batch_id TEXT NOT NULL,
    proposed INTEGER NOT NULL CHECK (proposed >= 0),
    accepted INTEGER NOT NULL CHECK (accepted >= 0 AND accepted <= proposed),
    created_at TEXT NOT NULL
);
CREATE INDEX memory_reflection_captures_chat
    ON memory_reflection_captures(conversation_id, id);
"""
