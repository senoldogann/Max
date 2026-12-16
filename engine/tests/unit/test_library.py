"""The library listing's pure transforms: kinds, sources, items (tasks 572 and 731)."""

from maxd.attachments.records import AttachmentKind
from maxd.library import (
    LibraryItem,
    LibraryRow,
    item,
    item_kind,
    item_source,
    items,
)


def _row(
    key: str,
    created_at: str,
    kind: AttachmentKind,
    run_id: str | None,
    name: str,
    media_type: str,
    byte_size: int,
    message_id: str | None = None,
) -> LibraryRow:
    return LibraryRow(
        id=key,
        conversation_id="chat",
        kind=kind,
        name=name,
        media_type=media_type,
        byte_size=byte_size,
        created_at=created_at,
        run_id=run_id,
        message_id=message_id,
    )


def test_kind_maps_images_to_media_and_the_rest_to_files() -> None:
    assert item_kind("image") == "media"
    assert item_kind("video") == "media"
    assert item_kind("pdf") == "file"
    assert item_kind("text") == "file"


def test_source_maps_an_upload_to_you_and_a_drawn_row_to_max() -> None:
    assert item_source(None) == "you"
    assert item_source("run") == "max"


def test_item_carries_the_row_fields_and_the_mapped_ones() -> None:
    row = _row(
        "key",
        "2026-12-01T10:00:00+00:00",
        "text",
        None,
        "notes.txt",
        "text/plain",
        7,
        message_id="msg-1",
    )
    assert item(row) == LibraryItem(
        id="key",
        kind="file",
        source="you",
        name="notes.txt",
        content_type="text/plain",
        size=7,
        created_at="2026-12-01T10:00:00+00:00",
        conversation_id="chat",
        message_id="msg-1",
    )


def test_items_maps_rows_in_the_order_read() -> None:
    drawn = _row("b", "2026-12-02T10:00:00+00:00", "image", "run", "drawing.png", "image/png", 10)
    older = _row("a", "2026-12-01T10:00:00+00:00", "pdf", None, "plan.pdf", "application/pdf", 9)
    listing = items([drawn, older])
    assert [entry.kind for entry in listing] == ["media", "file"]
    assert [entry.source for entry in listing] == ["max", "you"]
