"""Unit tests: the engine's own metadata strip, and what it reads off an image.

The client strips location data before it uploads; the engine repeats the
strip because it is the authority (docs/composer-attachments.md, "Limits").
No decoder runs: the metadata segments are removed from the file and the
pixels are untouched.
"""

import pytest

from maxd.attachments.image import image_size, strip_metadata
from maxd.attachments.sniff import PNG_SIGNATURE, UnsupportedAttachment
from support.attachments import jpeg, jpeg_segment, png, png_chunk, progressive_jpeg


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


def _with_segments_before_frame(segments: list[bytes]) -> bytes:
    """A JPEG with ``segments`` placed after its JFIF header."""
    original = jpeg(64, 48, metadata=False)
    jfif_end = 2 + 2 + 16
    return original[:jfif_end] + b"".join(segments) + original[jfif_end:]


def test_a_second_jpeg_after_the_end_marker_is_dropped() -> None:
    """Review H2: an appended JPEG (an MPF gain map, a polyglot) kept its own Exif GPS."""
    first = jpeg(64, 48, metadata=False)
    second = jpeg(32, 24, metadata=True)
    motion_trailer = b"ftypmp42\x00\x00\xa9xyz+41.0082+028.9784/"
    stripped = strip_metadata(first + second + motion_trailer)
    assert stripped == first
    assert b"GPS SECRET" not in stripped and b"xyz" not in stripped


def test_only_pixel_describing_application_segments_survive() -> None:
    """Review H2: APP11 (C2PA/JUMBF), APP2 MPF and vendor APPn survived the blacklist."""
    icc = jpeg_segment(0xE2, b"ICC_PROFILE\x00\x01\x01colour")
    adobe = jpeg_segment(0xEE, b"Adobe\x00\x64\x00\x00\x00\x00\x01")
    dropped = [
        jpeg_segment(0xEB, b"JP\x00\x01jumb c2pa GPS SECRET"),
        jpeg_segment(0xE2, b"MPF\x00II*\x00 GPS SECRET"),
        jpeg_segment(0xE3, b"Meta GPS SECRET"),
        jpeg_segment(0xEF, b"Vendor GPS SECRET"),
        jpeg_segment(0xE0, b"JFXX\x00 GPS SECRET"),
    ]
    stripped = strip_metadata(_with_segments_before_frame([icc, adobe, *dropped]))
    assert b"GPS SECRET" not in stripped
    assert icc in stripped and adobe in stripped
    assert image_size(stripped) == (64, 48)


def test_a_jpeg_that_never_reaches_its_end_marker_is_refused() -> None:
    """Review H2: an unwalkable tail was copied as it came."""
    unterminated = jpeg(10, 10, metadata=False).removesuffix(b"\xff\xd9")
    with pytest.raises(UnsupportedAttachment):
        _ = strip_metadata(unterminated + b"GPS SECRET")


def test_unknown_png_chunks_and_bytes_after_iend_are_dropped() -> None:
    """Review H2: caBX (C2PA), zxIf/exIf and a trailer after IEND survived."""
    original = png(20, 10, metadata=False)
    iend = png_chunk(b"IEND", b"")
    extra = (
        png_chunk(b"caBX", b"jumb c2pa GPS SECRET")
        + png_chunk(b"zxIf", b"GPS SECRET")
        + png_chunk(b"exIf", b"GPS SECRET")
    )
    kept = png_chunk(b"pHYs", bytes(9)) + png_chunk(b"sRGB", b"\x00")
    body = original.removesuffix(iend)
    stripped = strip_metadata(body + extra + kept + iend + b"GPS SECRET trailer")
    assert b"GPS SECRET" not in stripped
    assert kept in stripped
    assert stripped.endswith(iend)
    assert image_size(stripped) == (20, 10)


def test_a_png_without_iend_is_refused() -> None:
    unterminated = png(20, 10, metadata=False).removesuffix(png_chunk(b"IEND", b""))
    with pytest.raises(UnsupportedAttachment):
        _ = strip_metadata(unterminated)
