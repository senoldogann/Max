"""Task 211: a privacy-clean delivery ledger for automatic Ideas."""

SQL = """
CREATE TABLE idea_pushes (
    idea_id TEXT PRIMARY KEY NOT NULL,
    idea_ids TEXT NOT NULL CHECK (json_valid(idea_ids)),
    kind TEXT NOT NULL CHECK (kind = 'idea'),
    admitted_at TEXT NOT NULL,
    delivery_day TEXT UNIQUE,
    state TEXT NOT NULL CHECK (state IN ('pending', 'sending', 'skipped',
                                        'accepted', 'failed', 'unknown')),
    apns_status INTEGER CHECK (apns_status BETWEEN 100 AND 599),
    reason TEXT NOT NULL CHECK (reason IN ('new', 'quiet_hours', 'zone_unavailable',
        'apns_off', 'idea_gone', 'daily_limit', 'claimed', 'accepted', 'failed', 'unknown'))
);
CREATE INDEX idea_pushes_pending ON idea_pushes(admitted_at, idea_id) WHERE state = 'pending';
"""
