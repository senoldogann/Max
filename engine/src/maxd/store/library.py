"""The library listing's read: one SELECT for one page of stored rows.

SQLite sorts and cuts the page (newest first, the id breaking a tie on
the created time), so a page of twenty reads twenty rows however many
are stored (task 731). The pure transforms (rows to items) live in
``maxd.library``; this module is the thin adapter that reads the rows
and hands them over. A video's size/duration are probed from its
file's headers here (task 871); they are stored nowhere.
"""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import cast

from maxd.attachments.records import AttachmentKind
from maxd.attachments.video import probe_video
from maxd.library import LibraryItem, LibraryRow, items
from maxd.store.db import connect

#: One row's columns, in ``_Row`` order; title by join (task 871).
_FIELDS = (
    "a.id, a.conversation_id, a.kind, a.name, a.media_type, a.byte_size,"
    " a.created_at, a.run_id, a.message_id, c.title, a.width, a.height"
)

#: The newest ``limit`` rows; the id breaks a tie on the created time.
_PAGE = (
    f"SELECT {_FIELDS} FROM attachments a"
    " LEFT JOIN conversations c ON c.id = a.conversation_id"
    " ORDER BY a.created_at DESC, a.id DESC LIMIT ?"
)

type _Row = tuple[
    str,
    str,
    AttachmentKind,
    str,
    str,
    int,
    str,
    str | None,
    str | None,
    str | None,
    int | None,
    int | None,
]


def list_library(database_path: Path, attachments_dir: Path, limit: int) -> list[LibraryItem]:
    """The newest ``limit`` library items over every stored row."""
    with closing(connect(database_path)) as db:
        rows = cast("list[_Row]", db.execute(_PAGE, (limit,)).fetchall())
    return items([_row(row, attachments_dir) for row in rows])


def _row(row: _Row, attachments_dir: Path) -> LibraryRow:
    stored = LibraryRow(*row)
    if stored.kind != "video":
        return stored
    meta = probe_video(attachments_dir / stored.id)
    return replace(
        stored,
        width=meta.width,
        height=meta.height,
        duration_seconds=meta.duration_seconds,
    )
