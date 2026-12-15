"""The library listing's read: one SELECT over the stored rows.

The pure transforms (rows to items, sorting, paging) live in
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
_FIELDS = "id, conversation_id, kind, name, media_type, byte_size, created_at, run_id"

type _Row = tuple[str, str, AttachmentKind, str, str, int, str, str | None]


def list_library(database_path: Path, limit: int) -> list[LibraryItem]:
    """The newest ``limit`` library items over every stored row."""
    with closing(connect(database_path)) as db:
        rows = cast(
            "list[_Row]",
            db.execute(f"SELECT {_FIELDS} FROM attachments").fetchall(),
        )
    return items([LibraryRow(*row) for row in rows], limit)
