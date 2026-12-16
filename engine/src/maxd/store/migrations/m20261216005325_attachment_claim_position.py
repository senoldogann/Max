"""Task 760: a claimed attachment keeps its place in the owner's send.

``claim_position`` is the file's index in the send's ``attachment_ids``,
written in the claim transaction. History, the provider's input and a
retry's replay check read a message's files in that order. Rows claimed
before this migration, and pictures a run drew, keep NULL and fall back to
upload order.
"""

SQL = """
ALTER TABLE attachments ADD COLUMN claim_position INTEGER
    CHECK (claim_position IS NULL OR claim_position >= 0);
"""
