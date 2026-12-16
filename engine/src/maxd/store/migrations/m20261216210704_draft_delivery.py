"""Task 912: widen only the stored draft states; copy every existing draft."""

SQL = """
    CREATE TABLE new_message_drafts (
        id TEXT PRIMARY KEY NOT NULL,
        conversation_id TEXT NOT NULL REFERENCES conversations(id),
        run_id TEXT NOT NULL REFERENCES runs(id),
        recipient TEXT NOT NULL,
        text TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'sent', 'discarded', 'sending', 'delivery_unknown')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        claim TEXT CHECK ((status = 'sending') = (claim IS NOT NULL))
    );
    INSERT INTO new_message_drafts
        SELECT id, conversation_id, run_id, recipient, text, status, created_at, updated_at, NULL
        FROM message_drafts;
    DROP TABLE message_drafts;
    ALTER TABLE new_message_drafts RENAME TO message_drafts;
    CREATE INDEX message_drafts_conversation ON message_drafts(conversation_id);
    """
