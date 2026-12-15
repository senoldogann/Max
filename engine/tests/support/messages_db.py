"""A synthetic Messages ``chat.db`` with the real schema's columns the tools read.

The tables and column names follow macOS 26's ``~/Library/Messages/chat.db``
(``message``, ``handle``, ``chat`` and the two join tables), in WAL mode as
Messages keeps it. Times are nanoseconds since 2001-01-01, and a body can
live in ``attributedBody`` alone, as newer macOS stores it.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

from maxd.messages.logic import apple_nanoseconds

_SCHEMA = """
CREATE TABLE handle (ROWID INTEGER PRIMARY KEY AUTOINCREMENT UNIQUE, id TEXT NOT NULL,
    country TEXT, service TEXT NOT NULL, uncanonicalized_id TEXT, person_centric_id TEXT);
CREATE TABLE chat (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT UNIQUE NOT NULL,
    style INTEGER, state INTEGER, account_id TEXT, properties BLOB, chat_identifier TEXT,
    service_name TEXT, room_name TEXT, display_name TEXT, group_id TEXT);
CREATE TABLE message (ROWID INTEGER PRIMARY KEY AUTOINCREMENT, guid TEXT UNIQUE NOT NULL,
    text TEXT, attributedBody BLOB, handle_id INTEGER DEFAULT 0, service TEXT,
    date INTEGER, date_read INTEGER, is_from_me INTEGER DEFAULT 0, cache_roomnames TEXT);
CREATE TABLE chat_message_join (chat_id INTEGER REFERENCES chat (ROWID) ON DELETE CASCADE,
    message_id INTEGER REFERENCES message (ROWID) ON DELETE CASCADE, message_date INTEGER DEFAULT 0,
    PRIMARY KEY (chat_id, message_id));
CREATE TABLE chat_handle_join (chat_id INTEGER REFERENCES chat (ROWID) ON DELETE CASCADE,
    handle_id INTEGER REFERENCES handle (ROWID) ON DELETE CASCADE, UNIQUE(chat_id, handle_id));
"""


def attributed_body(text: str) -> bytes:
    """An ``attributedBody`` typedstream as Messages writes one, holding ``text``."""
    data = text.encode()
    size = bytes([len(data)]) if len(data) < 0x80 else b"\x81" + len(data).to_bytes(2, "little")
    return (
        b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00"
        b"\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+"
        + size
        + data
        + b"\x86\x84\x02iI\x01\x05\x92\x84\x84\x84\x0cNSDictionary\x00\x94\x84\x01i\x01\x92"
    )


class ChatDb:
    """Builds the database; the writer stays open so new rows sit in the WAL."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._db = sqlite3.connect(path)
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.execute("PRAGMA wal_autocheckpoint = 0")
        self._db.executescript(_SCHEMA)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def handle(self, value: str) -> int:
        cursor = self._db.execute(
            "INSERT INTO handle (id, service) VALUES (?, 'iMessage')", (value,)
        )
        self._db.commit()
        return int(cursor.lastrowid or 0)

    def chat(self, guid: str, handles: tuple[int, ...], name: str | None = None) -> int:
        cursor = self._db.execute(
            "INSERT INTO chat (guid, chat_identifier, service_name, display_name) "
            "VALUES (?, ?, 'iMessage', ?)",
            (guid, guid.split(";")[-1], name),
        )
        chat_id = int(cursor.lastrowid or 0)
        for handle in handles:
            self._db.execute("INSERT INTO chat_handle_join VALUES (?, ?)", (chat_id, handle))
        self._db.commit()
        return chat_id

    def message(
        self,
        chat: int,
        handle: int,
        sent_at: datetime,
        text: str,
        from_me: bool = False,
        body_only: bool = False,
    ) -> None:
        date = apple_nanoseconds(sent_at)
        cursor = self._db.execute(
            "INSERT INTO message (guid, text, attributedBody, handle_id, service, date, "
            "is_from_me) VALUES (?, ?, ?, ?, 'iMessage', ?, ?)",
            (
                f"guid-{date}-{handle}-{chat}",
                None if body_only else text,
                attributed_body(text),
                0 if from_me else handle,
                date,
                int(from_me),
            ),
        )
        self._db.execute(
            "INSERT INTO chat_message_join VALUES (?, ?, ?)", (chat, cursor.lastrowid, date)
        )
        self._db.commit()
