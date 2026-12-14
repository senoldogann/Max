"""Unit tests: an upload is what its bytes say, never what its name claims.

The engine is the authority on a file's type (docs/composer-attachments.md,
"Limits"), so a renamed binary is refused and a text file needs both an
allowed suffix and UTF-8 text.
"""

import pytest

from maxd.attachments.sniff import (
    UnsupportedAttachment,
    media_type,
    sniff_kind,
    text_body,
    text_media_type,
)
from support.attachments import jpeg, pdf, png


@pytest.mark.parametrize(
    ("data", "name", "kind", "stored"),
    [
        (jpeg(4, 4, metadata=False), "photo.jpg", "image", "image/jpeg"),
        (png(4, 4, metadata=False), "screenshot.png", "image", "image/png"),
        (pdf(1), "report.pdf", "pdf", "application/pdf"),
        (b"# Notes\n\nhello", "notes.md", "text", "text/markdown"),
        (b"a,b\n1,2\n", "table.csv", "text", "text/csv"),
        (b'{"a": 1}', "data.json", "text", "application/json"),
        (b"plain words", "notes.txt", "text", "text/plain"),
        (b"PLAIN", "notes.TXT", "text", "text/plain"),
    ],
)
def test_every_allowed_type_is_accepted_and_named(
    data: bytes, name: str, kind: str, stored: str
) -> None:
    assert sniff_kind(data, name) == kind
    assert media_type(data, name) == stored


def test_a_renamed_executable_is_refused() -> None:
    """An .exe named .txt has no text: a NUL byte rules it out."""
    assert text_body(b"MZ\x90\x00\x03\x00\x00\x00") is None
    with pytest.raises(UnsupportedAttachment, match="not supported"):
        _ = sniff_kind(b"MZ\x90\x00\x03\x00\x00\x00", "notes.txt")
    with pytest.raises(UnsupportedAttachment, match="not supported"):
        _ = sniff_kind(b"\x7fELF\x02\x01\x01", "photo.jpg")


def test_a_text_file_needs_an_allowed_suffix_even_when_it_is_utf8() -> None:
    with pytest.raises(UnsupportedAttachment):
        _ = sniff_kind(b"just words", "notes.weird")
    assert text_media_type("notes.weird") is None


def test_text_must_be_valid_utf8() -> None:
    assert text_body("Türkçe metin".encode()) == "Türkçe metin"
    assert text_body(b"\xff\xfe broken") is None
    assert text_body(b"bell\x07here") is None
    assert text_body(b"tab\tnewline\ncarriage\r") == "tab\tnewline\ncarriage\r"


def test_a_byte_order_mark_never_reaches_the_prompt() -> None:
    assert text_body("\ufeffhello".encode()) == "hello"


def test_the_signature_wins_over_an_image_suffix() -> None:
    """A JPEG called .png is still a JPEG, and its stored type says so."""
    assert sniff_kind(jpeg(2, 2, metadata=False), "photo.png") == "image"
    assert media_type(jpeg(2, 2, metadata=False), "photo.png") == "image/jpeg"
