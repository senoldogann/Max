"""Task 574: video attachments.

The kind CHECK gains 'video' and the size bound rises from the old largest
file (20 MiB) to a video's (200 MiB), so the table is rebuilt in SQLite's
documented order (foreign_keys off in migrate, copy, drop, rename, recreate
the indexes, foreign_key_check before commit). Every column the later
migrations added (run_id) and every row carries over unchanged; a video row
has no dimensions and no page count, like a text file.
"""

SQL = """
CREATE TABLE attachments_new (
    id TEXT PRIMARY KEY NOT NULL,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    message_id TEXT REFERENCES messages(id),
    kind TEXT NOT NULL CHECK (kind IN ('image', 'pdf', 'text', 'video')),
    name TEXT NOT NULL,
    media_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size BETWEEN 1 AND 209715200),
    sha256 TEXT NOT NULL,
    width INTEGER CHECK (width IS NULL OR width > 0),
    height INTEGER CHECK (height IS NULL OR height > 0),
    page_count INTEGER CHECK (page_count IS NULL OR page_count > 0),
    created_at TEXT NOT NULL,
    run_id TEXT,
    CHECK ((kind = 'image') = (width IS NOT NULL)),
    CHECK ((kind = 'image') = (height IS NOT NULL)),
    CHECK ((kind = 'pdf') = (page_count IS NOT NULL))
);
INSERT INTO attachments_new (
    id, conversation_id, message_id, kind, name, media_type, byte_size,
    sha256, width, height, page_count, created_at, run_id
)
SELECT id, conversation_id, message_id, kind, name, media_type, byte_size,
    sha256, width, height, page_count, created_at, run_id
FROM attachments;
DROP TABLE attachments;
ALTER TABLE attachments_new RENAME TO attachments;
CREATE INDEX attachments_message ON attachments(message_id);
CREATE INDEX attachments_conversation ON attachments(conversation_id);
CREATE INDEX attachments_unclaimed_created
    ON attachments(created_at) WHERE message_id IS NULL;
CREATE INDEX attachments_drawn ON attachments(run_id) WHERE run_id IS NOT NULL;
"""
