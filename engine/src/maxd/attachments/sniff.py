"""What an uploaded file is, decided by its bytes and never by its name.

A renamed ``.exe`` is refused: the signature decides, the extension only
allows a text file whose bytes are valid UTF-8 text. HEIC is what the client
converts before uploading (docs/composer-attachments.md, "Limits"); the
engine stores JPEG and PNG, the two image types every provider takes. A
video (task 574) is an ISO-BMFF file whose first box is ``ftyp`` with an
MP4-family or QuickTime major brand; the name never makes one.
"""

from pathlib import PurePosixPath

from maxd.attachments.records import AttachmentKind

JPEG_SIGNATURE = b"\xff\xd8\xff"
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PDF_SIGNATURE = b"%PDF-"

#: The image types the engine stores, in the order the limits list them.
JPEG_MEDIA_TYPE = "image/jpeg"
PNG_MEDIA_TYPE = "image/png"
IMAGE_MEDIA_TYPES = (JPEG_MEDIA_TYPE, PNG_MEDIA_TYPE)

#: The video types the engine stores, in the order the limits list them.
MP4_MEDIA_TYPE = "video/mp4"
QUICKTIME_MEDIA_TYPE = "video/quicktime"
VIDEO_MEDIA_TYPES = (MP4_MEDIA_TYPE, QUICKTIME_MEDIA_TYPE)

#: The ``ftyp`` major brands stored as MP4: the ISO-BMFF base brands and the
#: MP4/M4V brands phones and cameras write. Deliberately absent: the audio
#: brands (``M4A ``), the still-image brands (``avif``, ``heic``) and 3GP,
#: which are not the MP4/MOV videos task 574 accepts.
_MP4_BRANDS = frozenset(
    {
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
    }
)

#: The ``ftyp`` major brand stored as QuickTime (a ``.mov``).
_QUICKTIME_BRAND = b"qt  "

#: The text files Max accepts, by lowercased suffix, and what each is stored as.
TEXT_MEDIA_TYPES: dict[str, str] = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".csv": "text/csv",
    ".json": "application/json",
}


class UnsupportedAttachment(ValueError):
    """The bytes are not one of the types Max accepts."""


def sniff_kind(data: bytes, name: str) -> AttachmentKind:
    """The kind of ``data``, or :class:`UnsupportedAttachment`.

    The signature wins over ``name``: an image is stored as an image whatever
    the name says, and a text file needs both an allowed suffix and UTF-8
    text that holds no control bytes.
    """
    if data.startswith(JPEG_SIGNATURE):
        return "image"
    if data.startswith(PNG_SIGNATURE):
        return "image"
    if data.startswith(PDF_SIGNATURE):
        return "pdf"
    if video_media_type(data) is not None:
        return "video"
    if text_media_type(name) is not None and text_body(data) is not None:
        return "text"
    raise UnsupportedAttachment("This file type is not supported.")


def video_media_type(data: bytes) -> str | None:
    """The stored media type of an MP4/QuickTime video, else ``None``."""
    return video_media_type_head(data[:24], len(data))


def video_media_type_head(head: bytes, total_size: int) -> str | None:
    """The video type decided by a file's first bytes and its whole size.

    Sniffing a 200 MiB video must not read it: ``head`` holds the first
    24 bytes (or the whole file when it is shorter) and ``total_size``
    the streamed byte count, and the answer is the one the whole bytes
    would give. The first box must be ``ftyp``: a 4-byte big-endian size,
    the ``ftyp`` type, a major brand, a minor version and whole 4-byte
    compatible brands, all inside the file. A size of 1 means a 64-bit
    largesize follows the type; a size of 0 (the box runs to the end of
    the file) is refused, as is a box that claims more bytes than the
    file holds or ends mid-brand. The major brand alone decides the
    type: an unknown major brand is refused even when a compatible brand
    is known, so a renamed file cannot borrow a brand it does not lead
    with. Nothing past the ``ftyp`` box is looked at, by decision: the
    ``moov`` box and the media data are not validated, so a file that
    leads with a known brand is stored as a video even when no player
    could play the rest (docs/composer-attachments.md, "Limits").
    """
    if total_size < 16 or len(head) < 16 or head[4:8] != b"ftyp":
        return None
    size = int.from_bytes(head[0:4], "big")
    header = 8
    if size == 1:
        if total_size < 24 or len(head) < 24:
            return None
        size = int.from_bytes(head[8:16], "big")
        header = 16
    if size < header + 8 or size > total_size or (size - header - 8) % 4:
        return None
    major = head[header : header + 4]
    if major == _QUICKTIME_BRAND:
        return QUICKTIME_MEDIA_TYPE
    if major in _MP4_BRANDS:
        return MP4_MEDIA_TYPE
    return None


def text_media_type(name: str) -> str | None:
    """The stored media type for an allowed text suffix, else ``None``."""
    return TEXT_MEDIA_TYPES.get(PurePosixPath(name.lower()).suffix)


def text_body(data: bytes) -> str | None:
    """``data`` as text when it is UTF-8 without control bytes, else ``None``.

    A byte order mark is dropped: it would otherwise reach the prompt as a
    zero-width character. Tab, newline and carriage return are the only
    control characters a text file may hold.
    """
    if b"\x00" in data:
        return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    for char in text:
        if char in "\t\n\r":
            continue
        if ord(char) < 0x20 or ord(char) == 0x7F:
            return None
    return text


def media_type(data: bytes, name: str) -> str:
    """The stored media type of bytes already accepted by :func:`sniff_kind`."""
    if data.startswith(JPEG_SIGNATURE):
        return JPEG_MEDIA_TYPE
    if data.startswith(PNG_SIGNATURE):
        return PNG_MEDIA_TYPE
    if data.startswith(PDF_SIGNATURE):
        return "application/pdf"
    video_type = video_media_type(data)
    if video_type is not None:
        return video_type
    text_type = text_media_type(name)
    if text_type is None:
        raise UnsupportedAttachment("This file type is not supported.")
    return text_type
