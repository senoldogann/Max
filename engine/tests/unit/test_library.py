"""The library listing's pure transforms: kinds, sources, ordering, paging (task 572)."""

from maxd.attachments.records import AttachmentKind
from maxd.library import (
    LibraryItem,
    LibraryRow,
    item,
    item_kind,
    item_source,
    items,
    page,
)


def _row(
    key: str,
    created_at: str,
    kind: AttachmentKind,
    run_id: str | None,
    name: str,
    media_type: str,
    byte_size: int,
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
    )


def _image(key: str, created_at: str) -> LibraryRow:
    return _row(key, created_at, "image", None, "photo.png", "image/png", 10)


def test_kind_maps_images_to_media_and_the_rest_to_files() -> None:
    assert item_kind("image") == "media"
    assert item_kind("pdf") == "file"
    assert item_kind("text") == "file"


def test_source_maps_an_upload_to_you_and_a_drawn_row_to_max() -> None:
    assert item_source(None) == "you"
    assert item_source("run") == "max"


def test_page_lists_newest_first_and_cuts_at_the_limit() -> None:
    older = _image("a", "2026-12-01T10:00:00+00:00")
    newer = _image("b", "2026-12-02T10:00:00+00:00")
    newest = _image("c", "2026-12-03T10:00:00+00:00")
    assert page([older, newest, newer], 2) == [newest, newer]


def test_page_breaks_a_created_at_tie_by_id() -> None:
    first = _image("a", "2026-12-01T10:00:00+00:00")
    second = _image("b", "2026-12-01T10:00:00+00:00")
    assert page([first, second], 2) == [second, first]


def test_page_keeps_every_row_when_the_limit_is_larger() -> None:
    rows = [_image("a", "2026-12-01T10:00:00+00:00"), _image("b", "2026-12-02T10:00:00+00:00")]
    assert page(rows, 5) == [rows[1], rows[0]]


def test_item_carries_the_row_fields_and_the_mapped_ones() -> None:
    row = _row("key", "2026-12-01T10:00:00+00:00", "text", None, "notes.txt", "text/plain", 7)
    assert item(row) == LibraryItem(
        id="key",
        kind="file",
        source="you",
        name="notes.txt",
        content_type="text/plain",
        size=7,
        created_at="2026-12-01T10:00:00+00:00",
        conversation_id="chat",
    )


def test_items_maps_a_page_of_rows() -> None:
    older = _row("a", "2026-12-01T10:00:00+00:00", "pdf", None, "plan.pdf", "application/pdf", 9)
    drawn = _row("b", "2026-12-02T10:00:00+00:00", "image", "run", "drawing.png", "image/png", 10)
    listing = items([older, drawn], 2)
    assert [entry.kind for entry in listing] == ["media", "file"]
    assert [entry.source for entry in listing] == ["max", "you"]
