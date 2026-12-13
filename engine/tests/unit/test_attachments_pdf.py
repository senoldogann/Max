"""Unit tests: the PDF page count, plain and inside an object stream."""

import pytest

from maxd.attachments.pdf import pdf_page_count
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
