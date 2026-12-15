"""Task 645: a result item needs its source message id.

Keep the id even after the source goes away; this is a row check, not a foreign key.
"""

SQL = """
CREATE TABLE messages_new (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    run_id TEXT REFERENCES runs(id),
    search_text TEXT,
    search_text_tr TEXT,
    items_json TEXT,
    items_schema INTEGER,
    kind TEXT CHECK (kind IS NULL OR kind = 'scheduled_event'),
    tool_digest TEXT,
    reply_to_message_id TEXT,
    reply_to_item_id TEXT,
    reply_to_option_id TEXT,
    origin TEXT CHECK (origin IS NULL OR origin = 'idea'),
    CONSTRAINT reply_item_requires_message
        CHECK (reply_to_item_id IS NULL OR reply_to_message_id IS NOT NULL)
);
INSERT INTO messages_new (
    id, conversation_id, role, text, created_at, run_id, search_text,
    search_text_tr, items_json, items_schema, kind, tool_digest,
    reply_to_message_id, reply_to_item_id, reply_to_option_id, origin
)
SELECT id, conversation_id, role, text, created_at, run_id, search_text,
    search_text_tr, items_json, items_schema, kind, tool_digest,
    reply_to_message_id, reply_to_item_id, reply_to_option_id, origin
FROM messages;
DROP TABLE messages;
ALTER TABLE messages_new RENAME TO messages;
CREATE INDEX messages_conversation_created
    ON messages(conversation_id, created_at, id);
CREATE UNIQUE INDEX messages_run_role ON messages(run_id, role) WHERE run_id IS NOT NULL;
"""
