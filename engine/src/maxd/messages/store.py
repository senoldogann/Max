"""Thin read-only adapter over the Messages database (``~/Library/Messages/chat.db``).

The database is opened read-only through a ``file:`` URI with
``query_only`` on, so nothing Max does can write to it. ``mode=ro`` sees
the write-ahead log, where a code that arrived a minute ago still sits; if
that open fails (no shared-memory file to read), it falls back to
``immutable=1``, which never touches the log or the lock files. Reading
needs Full Disk Access for MaxAgent; macOS never prompts for it, so a read
without it fails at once with the error naming the Settings pane, never
hanging. Nothing here logs: message text stays in the values it returns.
"""

import errno
import sqlite3
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from maxd.messages.codes import IncomingText
from maxd.messages.logic import (
    Message,
    Thread,
    apple_nanoseconds,
    apple_time,
    message_body,
)

type DiskAccess = Literal["granted", "denied"]

#: Where the owner's Messages keep their chats.
CHAT_DB = Path.home() / "Library" / "Messages" / "chat.db"
#: A file only Full Disk Access can open, to probe the grant when Messages
#: was never set up and ``chat.db`` does not exist.
TCC_DB = Path.home() / "Library" / "Application Support" / "com.apple.TCC" / "TCC.db"
#: How long a read waits on Messages' own write lock.
_BUSY_SECONDS = 2.0

NO_ACCESS = (
    "Max cannot read Messages: Full Disk Access is off. Allow it for MaxAgent in "
    "System Settings → Privacy & Security → Full Disk Access, then try again."
)


class MessagesAccessError(RuntimeError):
    """Full Disk Access is missing; the message says where the owner grants it."""


class MessagesUnavailable(RuntimeError):
    """The Messages database cannot be read here (missing or unreadable)."""


def disk_access(opener: Callable[[Path], None], chat_db: Path, probe: Path) -> DiskAccess:
    """Whether this process may read protected files, without prompting.

    ``opener`` opens a path read-only and closes it again; a permission
    error means the grant is off. When ``chat.db`` is missing the TCC
    database decides; when that is missing too, nothing says yes.
    """
    for path in (chat_db, probe):
        try:
            opener(path)
        except PermissionError:
            return "denied"
        except FileNotFoundError:
            continue
        except OSError as error:
            if error.errno in (errno.EPERM, errno.EACCES):
                return "denied"
            continue
        return "granted"
    return "denied"


def open_and_close(path: Path) -> None:
    """Open ``path`` for reading and close it; raises what the open raised."""
    with path.open("rb"):
        pass


_THREADS = """
SELECT c.ROWID, c.guid, COALESCE(c.display_name, ''), MAX(m.date) AS last
FROM chat c
JOIN chat_message_join j ON j.chat_id = c.ROWID
JOIN message m ON m.ROWID = j.message_id
GROUP BY c.ROWID
ORDER BY last DESC
LIMIT ?
"""
_ONE_THREAD = "SELECT ROWID, guid, COALESCE(display_name, '') FROM chat WHERE guid = ?"
_PEOPLE = """
SELECT h.id FROM chat_handle_join ch JOIN handle h ON h.ROWID = ch.handle_id
WHERE ch.chat_id = ? ORDER BY h.id
"""
_MESSAGES = """
SELECT m.text, m.attributedBody, m.is_from_me, m.date, COALESCE(h.id, '')
FROM message m
JOIN chat_message_join j ON j.message_id = m.ROWID
LEFT JOIN handle h ON h.ROWID = m.handle_id
WHERE j.chat_id = ?
ORDER BY m.date DESC
LIMIT ?
"""
_INCOMING_SINCE = """
SELECT m.text, m.attributedBody, m.date, COALESCE(h.id, '')
FROM message m
LEFT JOIN handle h ON h.ROWID = m.handle_id
WHERE m.is_from_me = 0 AND m.date >= ?
ORDER BY m.date DESC
LIMIT 50
"""


class ChatDatabase:
    """Reads chats and recent incoming texts from a ``chat.db``."""

    def __init__(self, path: Path = CHAT_DB, probe: Path = TCC_DB) -> None:
        self._path = path
        self._probe = probe

    def access(self) -> DiskAccess:
        return disk_access(open_and_close, self._path, self._probe)

    def _connect(self) -> sqlite3.Connection:
        base = f"file:{quote(str(self._path))}"
        last: sqlite3.Error | None = None
        for flags in ("?mode=ro", "?mode=ro&immutable=1"):
            try:
                connection = sqlite3.connect(base + flags, uri=True, timeout=_BUSY_SECONDS)
                connection.execute("PRAGMA query_only = ON")
                # Every connection Max opens sets secure_delete (task 637),
                # this read-only one included, so no open site relies on
                # the SQLite build's default.
                connection.execute("PRAGMA secure_delete = ON")
                connection.execute("SELECT 1 FROM message LIMIT 1").fetchall()
            except sqlite3.Error as error:
                last = error
                continue
            return connection
        if self.access() == "denied":
            raise MessagesAccessError(NO_ACCESS)
        raise MessagesUnavailable(
            "The Messages database could not be read"
            + (f" ({type(last).__name__})." if last is not None else ".")
        )

    def threads(self, limit: int, per_thread: int) -> tuple[Thread, ...]:
        """The ``limit`` chats with the newest messages, each with its last ``per_thread``."""
        self._check_access()
        with self._session() as connection:
            rows = connection.execute(_THREADS, (limit,)).fetchall()
            return tuple(_thread(connection, row[0], row[1], row[2], per_thread) for row in rows)

    def thread(self, chat_id: str, limit: int) -> Thread | None:
        """One chat by the id a listing printed, or ``None`` when no chat has it."""
        self._check_access()
        with self._session() as connection:
            row = connection.execute(_ONE_THREAD, (chat_id,)).fetchone()
            return None if row is None else _thread(connection, row[0], row[1], row[2], limit)

    def incoming_since(self, since: datetime) -> tuple[IncomingText, ...]:
        """Texts received at or after ``since``, newest first, for code lookup."""
        self._check_access()
        with self._session() as connection:
            rows = connection.execute(_INCOMING_SINCE, (apple_nanoseconds(since),)).fetchall()
        return tuple(
            IncomingText("Messages", str(row[3]), apple_time(row[2]), message_body(row[0], row[1]))
            for row in rows
        )

    def _check_access(self) -> None:
        if self.access() == "denied":
            raise MessagesAccessError(NO_ACCESS)

    def _session(self) -> "_Closing":
        return _Closing(self._connect())


class _Closing:
    """``with`` over a connection that closes it (sqlite3's own only commits)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def __enter__(self) -> sqlite3.Connection:
        return self._connection

    def __exit__(self, *_: object) -> None:
        self._connection.close()


def _thread(connection: sqlite3.Connection, rowid: int, guid: str, name: str, limit: int) -> Thread:
    people = tuple(str(row[0]) for row in connection.execute(_PEOPLE, (rowid,)))
    rows = connection.execute(_MESSAGES, (rowid, limit)).fetchall()
    messages = tuple(
        Message(str(row[4]), bool(row[2]), apple_time(row[3]), message_body(row[0], row[1]))
        for row in reversed(rows)
    )
    return Thread(str(guid), str(name), people, messages)
