"""Unit tests: the PDF page count, plain and inside an object stream."""

import time
import tracemalloc
import zlib

import pytest

from maxd.attachments.pdf import MAX_INFLATE_WORK, MAX_OBJECT_STREAMS, pdf_page_count
from maxd.attachments.sniff import UnsupportedAttachment
from support.attachments import compressed_pdf, pdf


def test_plain_page_dictionaries_are_counted() -> None:
    assert pdf_page_count(pdf(1)) == 1
    assert pdf_page_count(pdf(7)) == 7


def test_the_page_tree_node_is_not_a_page() -> None:
    """``/Type /Pages`` is the tree; counting it would make a one-page file two."""
    assert b"/Type /Pages" in pdf(1)
    assert pdf_page_count(pdf(1)) == 1


def test_pages_inside_a_flate_compressed_object_stream_are_counted() -> None:
    assert pdf_page_count(compressed_pdf(12)) == 12


def test_a_file_with_no_pages_is_refused() -> None:
    with pytest.raises(UnsupportedAttachment, match="not a PDF"):
        _ = pdf_page_count(b"not a pdf at all")
    with pytest.raises(UnsupportedAttachment, match="no readable pages"):
        _ = pdf_page_count(b"%PDF-1.4\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n")


def _object_stream_pdf(stream: bytes) -> bytes:
    """A PDF with one ``/ObjStm`` stream holding ``stream`` as its data."""
    return (
        b"%PDF-1.5\n1 0 obj\n<< /Type /ObjStm /N 1 /First 0 /Filter /FlateDecode >>\n"
        + b"stream\n"
        + stream
        + b"\nendstream\nendobj\n%%EOF\n"
    )


def test_a_flate_bomb_is_refused_before_it_inflates_past_the_budget() -> None:
    """Review H1: 100 MiB of zeros in a ~100 KB stream used to inflate whole."""
    bomb = _object_stream_pdf(zlib.compress(bytes(100 * 1024 * 1024), 9))
    assert len(bomb) < 200 * 1024
    tracemalloc.start()
    started = time.monotonic()
    try:
        with pytest.raises(UnsupportedAttachment, match="too complex"):
            _ = pdf_page_count(bomb)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert time.monotonic() - started < 5
    assert peak < 3 * MAX_INFLATE_WORK


def test_many_object_stream_markers_are_scanned_in_linear_time() -> None:
    """Review H1: 2.3 MB of ``/ObjStm stream`` lines took 57 s when every
    marker copied the rest of the file and inflated it."""
    data = b"%PDF-1.5\n" + b"/ObjStm stream\n" * 150_000
    started = time.monotonic()
    with pytest.raises(UnsupportedAttachment, match="too complex"):
        _ = pdf_page_count(data)
    assert time.monotonic() - started < 2


def test_object_streams_up_to_the_cap_are_all_read() -> None:
    page = zlib.compress(b"<< /Type /Page /Parent 2 0 R >>")
    one = _object_stream_pdf(page).removeprefix(b"%PDF-1.5\n")
    data = b"%PDF-1.5\n" + one * MAX_OBJECT_STREAMS
    assert pdf_page_count(data) == MAX_OBJECT_STREAMS


def _stored_block(payload: bytes) -> bytes:
    """One uncompressed deflate block that is not the last."""
    size = len(payload)
    return b"\x00" + size.to_bytes(2, "little") + (size ^ 0xFFFF).to_bytes(2, "little") + payload


def test_nested_streams_cannot_read_the_file_once_per_marker() -> None:
    """Every block holds a marker and a fresh zlib header, so each of the
    1,000 streams inflates to the end of an 8 MB file: gigabytes of work
    without the shared budget."""
    payload = b"/ObjStm stream\n\x78\x01".rjust(8 * 1024, b" ")
    data = b"%PDF-1.5\n" + _stored_block(payload) * MAX_OBJECT_STREAMS
    started = time.monotonic()
    with pytest.raises(UnsupportedAttachment, match="too complex"):
        _ = pdf_page_count(data)
    assert time.monotonic() - started < 2


def test_endstream_is_not_the_start_of_a_stream() -> None:
    """Review H1: the scan read compressed data after ``endstream`` as a stream."""
    data = b"%PDF-1.5\n1 0 obj\n<< /Type /ObjStm >>\nendstream\n" + zlib.compress(
        b"<< /Type /Page >>"
    )
    with pytest.raises(UnsupportedAttachment, match="no readable pages"):
        _ = pdf_page_count(data)
