"""Unit tests: the engine's own metadata strip, and what it reads off an image.

The client strips location data before it uploads; the engine repeats the
strip because it is the authority (docs/composer-attachments.md, "Limits").
No decoder runs: the metadata segments are removed from the file and the
pixels are untouched.
"""

import pytest

from maxd.attachments.image import image_size, strip_metadata
from maxd.attachments.sniff import PNG_SIGNATURE, UnsupportedAttachment
from support.attachments import jpeg, png, progressive_jpeg


def test_a_jpegs_exif_gps_iptc_and_comment_are_gone_after_the_strip() -> None:
    original = jpeg(640, 480, metadata=True)
    assert b"GPS SECRET" in original and b"PRIVATE COMMENT" in original
    stripped = strip_metadata(original)
    assert b"GPS SECRET" not in stripped
    assert b"PRIVATE IPTC" not in stripped
    assert b"PRIVATE COMMENT" not in stripped
    # The JFIF header and the frame header stay: colour and size are not metadata.
    assert b"JFIF" in stripped
    assert image_size(stripped) == (640, 480)
    assert stripped.startswith(b"\xff\xd8") and stripped.endswith(b"\xff\xd9")
    # The entropy-coded data survives untouched.
    assert b"\x00\x11\x22\x33" in stripped


def test_a_pngs_exif_and_text_chunks_are_gone_after_the_strip() -> None:
    original = png(120, 90, metadata=True)
    assert b"GPS SECRET" in original and b"PRIVATE TEXT" in original
    stripped = strip_metadata(original)
    assert stripped.startswith(PNG_SIGNATURE)
    assert image_size(stripped) == (120, 90)
    for gone in (b"eXIf", b"tEXt", b"iTXt", b"GPS SECRET", b"PRIVATE TEXT"):
        assert gone not in stripped
    # IHDR, IDAT and IEND stay: the image itself is not touched.
    for kept in (b"IHDR", b"IDAT", b"IEND"):
        assert kept in stripped


def test_metadata_between_two_scans_is_stripped_too() -> None:
    """A progressive JPEG interleaves scans and markers; a strip that stops at
    the first start-of-scan would leave an Exif segment behind."""
    original = progressive_jpeg(320, 200)
    assert b"GPS SECRET" in original
    stripped = strip_metadata(original)
    assert b"GPS SECRET" not in stripped
    assert stripped.count(b"\xff\xda") == 2  # both scans kept
    assert b"\x00\x11\x22" in stripped and b"\x33\x44\x55" in stripped
    assert image_size(stripped) == (320, 200)


def test_a_file_that_is_neither_image_type_is_refused() -> None:
    with pytest.raises(UnsupportedAttachment):
        _ = strip_metadata(b"%PDF-1.4 not an image")
    with pytest.raises(UnsupportedAttachment):
        _ = image_size(b"%PDF-1.4 not an image")


def test_a_truncated_segment_is_refused_instead_of_guessed_at() -> None:
    broken = jpeg(10, 10, metadata=False)[:-6]
    broken = broken + b"\xff\xe1\x7f\xffExif"
    with pytest.raises(UnsupportedAttachment):
        _ = strip_metadata(broken)
