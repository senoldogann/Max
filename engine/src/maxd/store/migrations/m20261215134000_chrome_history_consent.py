"""The stored Chrome history consent tick (task 678).

One singleton row, like ``scheduler_state``: no row reads as off, the
default, and the first consent write creates it. Turning the tick off
keeps the imported rows; deleting them is task 680.
"""

SQL = """
CREATE TABLE chrome_history_consent (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);
"""
