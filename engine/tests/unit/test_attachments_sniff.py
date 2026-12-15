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
    video_media_type,
    video_media_type_head,
)
from support.attachments import jpeg, pdf, png, video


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
        (video(), "clip.mp4", "video", "video/mp4"),
        (video(b"qt  ", (b"qt  ",)), "clip.mov", "video", "video/quicktime"),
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


@pytest.mark.parametrize(
    "major",
    [
        b"isom",
        b"iso2",
        b"iso3",
        b"iso4",
        b"iso5",
        b"iso6",
        b"avc1",
        b"mp41",
        b"mp42",
        b"dash",
        b"M4V ",
        b"M4VH",
        b"M4VP",
    ],
)
def test_every_mp4_major_brand_is_a_video_whatever_the_name(major: bytes) -> None:
    """Task 574: the ftyp major brand decides, so a video named .txt is one."""
    assert sniff_kind(video(major), "notes.txt") == "video"
    assert media_type(video(major), "clip.bin") == "video/mp4"


def test_a_quicktime_major_brand_is_stored_as_quicktime() -> None:
    assert video_media_type(video(b"qt  ", (b"qt  ",))) == "video/quicktime"
    # A QuickTime compatible brand does not make an MP4 a .mov.
    assert video_media_type(video(b"isom", (b"qt  ",))) == "video/mp4"


def test_a_video_with_no_compatible_brands_and_a_largesize_ftyp_pass() -> None:
    assert video_media_type(video(b"mp42", ())) == "video/mp4"
    brands = b"isom" + (512).to_bytes(4, "big") + b"isom"
    largesize = (1).to_bytes(4, "big") + b"ftyp" + (len(brands) + 16).to_bytes(8, "big") + brands
    assert video_media_type(largesize) == "video/mp4"


@pytest.mark.parametrize(
    "data",
    [
        b"",  # nothing
        b"\x00\x00\x00\x18ftyp",  # truncated before the major brand
        b"\x00\x00\x00\x18ftypisom",  # truncated before the minor version
        (24).to_bytes(4, "big") + b"ftyp" + b"isom" + b"\x00" * 4,  # box claims 24, 16 arrived
        (12).to_bytes(4, "big") + b"ftyp" + b"isom",  # box too small for a minor version
        (18).to_bytes(4, "big") + b"ftyp" + b"isom" + b"\x00" * 6,  # ends mid-brand
        (0).to_bytes(4, "big") + b"ftyp" + b"isom" + b"\x00" * 4,  # size 0: runs to EOF
        (1).to_bytes(4, "big") + b"ftyp" + b"\x00" * 4,  # truncated largesize
        video(b"zzzz", (b"isom",)),  # unknown major, known compatible: refused
        video(b"M4A ", (b"M4A ",)),  # audio is not a video
        video(b"avif", (b"avif",)),  # a still image is not a video
        video(b"3gp4", (b"3gp4",)),  # 3GP is not MP4/MOV
        b"\x00\x00\x00\x08free" + video(),  # ftyp is not the first box
        b"MZ\x90\x00" + video()[4:],  # a renamed executable with an ftyp tail
    ],
)
def test_a_malformed_or_foreign_ftyp_is_not_a_video(data: bytes) -> None:
    assert video_media_type(data) is None
    with pytest.raises(UnsupportedAttachment, match="not supported"):
        _ = sniff_kind(data, "clip.mp4")


def test_a_video_is_sniffed_from_its_head_and_size_alone() -> None:
    """Task 574 review H2: sniffing a 200 MiB video must not read it.

    An ftyp box larger than the head still decides by its major brand
    when the whole file holds it, and is refused when it does not.
    """
    head = (4096).to_bytes(4, "big") + b"ftyp" + b"isom" + b"\x00" * 12
    assert len(head) == 24
    assert video_media_type_head(head, 8192) == "video/mp4"
    assert video_media_type_head(head, 4096) == "video/mp4"
    assert video_media_type_head(head, 2048) is None
    assert video_media_type_head(video()[:24], len(video())) == "video/mp4"
