"""Pure shapes and transforms of the library listing (task 572).

The library lists every file Max keeps a record of: what the owner
sent as attachments, what Max itself wrote, and browser downloads.
Today only attachment rows carry a complete stored record (id, name,
content type, size, created time, conversation), so the listing is
built from them: an upload is the owner's, a row a run drew is Max's.
Browser downloads and files written with Max's file tools keep no
record with these fields yet, so their sources land in a follow-up.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from maxd.attachments.records import AttachmentKind

#: What an item is: images (and videos, when they exist) are media.
LibraryKind = Literal["file", "media"]

#: Who produced the item. ``web`` is the browser's downloads; no stored
#: record can fill an item for them yet, so nothing lists as ``web`` today.
LibrarySource = Literal["you", "max", "web"]


@dataclass(frozen=True, slots=True)
class LibraryRow:
    """The stored columns one library item is built from."""

    id: str
    conversation_id: str
    kind: AttachmentKind
    name: str
    media_type: str
    byte_size: int
    created_at: str
    #: Null for an upload; set when a run drew the file.
    run_id: str | None


@dataclass(frozen=True, slots=True)
class LibraryItem:
    """One library item as the API sends it."""

    id: str
    kind: LibraryKind
    source: LibrarySource
    name: str
    content_type: str
    size: int
    created_at: str
    conversation_id: str | None


def item_kind(kind: AttachmentKind) -> LibraryKind:
    """An image is media; a PDF or a text file is a file."""
    return "media" if kind == "image" else "file"


def item_source(run_id: str | None) -> LibrarySource:
    """A row a run drew is Max's; an upload is the owner's."""
    return "max" if run_id is not None else "you"


def _order_key(row: LibraryRow) -> tuple[str, str]:
    return (row.created_at, row.id)


def page(rows: Sequence[LibraryRow], limit: int) -> list[LibraryRow]:
    """The newest ``limit`` rows; the id breaks a tie on the created time."""
    return sorted(rows, key=_order_key, reverse=True)[:limit]


def item(row: LibraryRow) -> LibraryItem:
    """One row as the API's item."""
    return LibraryItem(
        id=row.id,
        kind=item_kind(row.kind),
        source=item_source(row.run_id),
        name=row.name,
        content_type=row.media_type,
        size=row.byte_size,
        created_at=row.created_at,
        conversation_id=row.conversation_id,
    )


def items(rows: Sequence[LibraryRow], limit: int) -> list[LibraryItem]:
    """One page of library items: rows to items, newest first."""
    return [item(row) for row in page(rows, limit)]
