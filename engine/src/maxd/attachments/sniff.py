"""What an uploaded file is, decided by its bytes and never by its name.

A renamed ``.exe`` is refused: the signature decides, the extension only
allows a text file whose bytes are valid UTF-8 text. HEIC is what the client
converts before uploading (docs/composer-attachments.md, "Limits"); the
engine stores JPEG and PNG, the two image types every provider takes.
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
    if text_media_type(name) is not None and text_body(data) is not None:
        return "text"
    raise UnsupportedAttachment("This file type is not supported.")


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
    text_type = text_media_type(name)
    if text_type is None:
        raise UnsupportedAttachment("This file type is not supported.")
    return text_type
