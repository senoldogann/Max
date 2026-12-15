"""Task 460: the phone's approximate location on an owner turn.

The location is JSON on the message it rode in on, rounded before storage;
null on every message sent without one. The opt-in that lets the phone attach
one is a singleton row like ``scheduler_state``: no row reads as off, and the
first PUT creates it. Additive only.
"""

SQL = """
ALTER TABLE messages ADD COLUMN location_json TEXT;
CREATE TABLE turn_location_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);
"""
