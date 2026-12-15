"""Task 427: the vault's cross-store intent journal.

A row is written before the Keychain helper is asked to put or delete an
item and cleared in the same transaction that settles the entry row, so a
crash between the two stores leaves the intent behind and the next start
replays exactly that, never a guess from a helper listing. The account
only, never a value. Additive only.
"""

SQL = """
CREATE TABLE vault_pending_ops (
    account TEXT PRIMARY KEY NOT NULL,
    op TEXT NOT NULL CHECK (op IN ('put', 'delete')),
    created_at TEXT NOT NULL
);
"""
