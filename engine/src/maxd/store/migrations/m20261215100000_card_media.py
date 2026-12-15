"""Task 626: a picture the engine fetched for a card.

The id is random and the address is kept only as its hash, so the app never
sees the third-party address; the file name is random and the row names it.
Only successes are stored, so no status column: a failed fetch leaves no row
to remember. Additive only.
"""

SQL = """
CREATE TABLE media (
    id TEXT PRIMARY KEY,
    url_hash TEXT NOT NULL UNIQUE,
    file TEXT NOT NULL UNIQUE,
    media_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL CHECK (byte_size > 0),
    sha256 TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE INDEX media_fetched ON media(fetched_at);
"""
