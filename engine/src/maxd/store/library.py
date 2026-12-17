"""The library listing's read: one SELECT for one page of stored rows.

SQLite sorts and cuts the page (newest first, the id breaking a tie on
the created time), so a page of twenty reads twenty rows however many
are stored (task 731). The pure transforms (rows to items) live in
``maxd.library``; this module is the thin adapter that reads the rows
and hands them over.
"""

from contextlib import closing
from pathlib import Path
from typing import cast

from maxd.attachments.records import AttachmentKind
from maxd.library import LibraryItem, LibraryRow, items
from maxd.store.db import connect

#: One row's columns, in the order ``_Row`` reads them.
_FIELDS = "id, conversation_id, kind, name, media_type, byte_size, created_at, run_id, message_id"

#: The newest ``limit`` rows; the id breaks a tie on the created time.
_PAGE = f"SELECT {_FIELDS} FROM attachments ORDER BY created_at DESC, id DESC LIMIT ?"

type _Row = tuple[str, str, AttachmentKind, str, str, int, str, str | None, str | None]


def list_library(database_path: Path, limit: int) -> list[LibraryItem]:
    """The newest ``limit`` library items over every stored row."""
    with closing(connect(database_path)) as db:
        rows = cast(
            "list[_Row]",
            db.execute(_PAGE, (limit,)).fetchall(),
        )
    return items([LibraryRow(*row) for row in rows])
