"""Validate one uploaded file and produce what the store keeps.

The engine is the authority on every limit (docs/composer-attachments.md,
"Limits"): it sniffs the type from the bytes, checks the size and page
bounds, decodes a text file, reads an image's dimensions, and rewrites an
image without its metadata. The client checks the same things first, so this
step normally finds nothing to refuse.

Validation works on the staged file, not on bytes in memory
(:func:`prepare_staged`): the kind is sniffed from the first bytes and
each kind's size limit is checked against the streamed byte count, so a
200 MiB video is published file-to-file and a 200 MiB JPEG or PDF is
refused by its own limit without ever being read whole. Only a kind
whose limit already bounds it (image, PDF, text) is read into memory.
"""

from maxd.attachments.image import image_size, strip_metadata
from maxd.attachments.limits import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_EDGE,
    MAX_IMAGE_UPLOAD_BYTES,
    MAX_PDF_BYTES,
    MAX_PDF_PAGES,
    MAX_TEXT_BYTES,
    MAX_VIDEO_BYTES,
)
from maxd.attachments.pdf import pdf_page_count
from maxd.attachments.records import PreparedAttachment, StagedBody
from maxd.attachments.sniff import (
    JPEG_SIGNATURE,
    PDF_SIGNATURE,
    PNG_SIGNATURE,
    UnsupportedAttachment,
    media_type,
    sniff_kind,
    text_media_type,
    video_media_type,
    video_media_type_head,
)

#: Bytes sniffing needs: the longest signature, and an ``ftyp`` header
#: with its 64-bit largesize and major brand.
_SNIFF_BYTES = 24


class TooLarge(Exception):
    """The file is over the limit of its kind."""

    def __init__(self, limit_bytes: int) -> None:
        super().__init__(f"attachment is larger than {limit_bytes} bytes")
        self.limit_bytes = limit_bytes


class TooManyPages(Exception):
    """The PDF has more pages than one run may send."""

    def __init__(self, pages: int, limit: int) -> None:
        super().__init__(f"PDF has {pages} pages")
        self.pages = pages
        self.limit = limit


class ImageTooLarge(Exception):
    """The image's longest edge is over the limit, so the client must scale it."""

    def __init__(self, width: int, height: int, limit: int) -> None:
        super().__init__(f"image is {width}x{height}")
        self.width = width
        self.height = height
        self.limit = limit


def prepare(
    key: str, conversation_id: str, name: str, raw: bytes, raw_sha256: str
) -> PreparedAttachment:
    """The validated upload, with an image's metadata stripped out."""
    _refuse_oversized_text(raw, name)
    kind = sniff_kind(raw, name)
    stored_type = media_type(raw, name)
    width: int | None = None
    height: int | None = None
    page_count: int | None = None
    data = raw
    match kind:
        case "image":
            # The streaming cap is a video's now, so the raw photo body is
            # bounded here, before anything parses it.
            if len(raw) > MAX_IMAGE_UPLOAD_BYTES:
                raise TooLarge(MAX_IMAGE_UPLOAD_BYTES)
            width, height = image_size(raw)
            if max(width, height) > MAX_IMAGE_EDGE:
                raise ImageTooLarge(width, height, MAX_IMAGE_EDGE)
            data = strip_metadata(raw)
            if len(data) > MAX_IMAGE_BYTES:
                raise TooLarge(MAX_IMAGE_BYTES)
        case "pdf":
            if len(raw) > MAX_PDF_BYTES:
                raise TooLarge(MAX_PDF_BYTES)
            page_count = pdf_page_count(raw)
            if page_count > MAX_PDF_PAGES:
                raise TooManyPages(page_count, MAX_PDF_PAGES)
        case "text":
            # The size was checked before sniff_kind decoded the text.
            pass
        case "video":
            # Stored as received, dimensions unread: no parser dependency
            # for two numbers the apps can read from the file itself.
            if len(raw) > MAX_VIDEO_BYTES:
                raise TooLarge(MAX_VIDEO_BYTES)
    return PreparedAttachment(
        key=key,
        conversation_id=conversation_id,
        name=name,
        kind=kind,
        media_type=stored_type,
        width=width,
        height=height,
        page_count=page_count,
        raw_sha256=raw_sha256,
        byte_size=len(data),
        data=data,
    )


def prepare_staged(
    key: str, conversation_id: str, name: str, staged: StagedBody
) -> PreparedAttachment:
    """The validated upload, decided from the staged file's head and size.

    The refusals and their limits are :func:`prepare`'s, in its order; the
    difference is only what is read. A video is never read: its ``ftyp``
    head and byte count decide it, and the staged file itself is handed
    to the store to rename. An image, a PDF and a text file are refused
    by size from the byte count first, so only a body inside its kind's
    limit is read whole and handed to :func:`prepare`. Anything else is
    unsupported from its head alone, at any size.
    """
    head = staged.prefix(_SNIFF_BYTES)
    size = staged.byte_size
    video_type = video_media_type_head(head, size)
    if video_type is not None:
        if size > MAX_VIDEO_BYTES:
            raise TooLarge(MAX_VIDEO_BYTES)
        return PreparedAttachment(
            key=key,
            conversation_id=conversation_id,
            name=name,
            kind="video",
            media_type=video_type,
            width=None,
            height=None,
            page_count=None,
            raw_sha256=staged.sha256,
            byte_size=size,
            staged_path=staged.publish(),
        )
    if head.startswith((JPEG_SIGNATURE, PNG_SIGNATURE)):
        if size > MAX_IMAGE_UPLOAD_BYTES:
            raise TooLarge(MAX_IMAGE_UPLOAD_BYTES)
    elif head.startswith(PDF_SIGNATURE):
        if size > MAX_PDF_BYTES:
            raise TooLarge(MAX_PDF_BYTES)
    elif text_media_type(name) is not None:
        # A would-be text file over its limit is refused before it is
        # decoded, as in prepare; a signed file never reaches here, so a
        # video named .txt keeps its own limit above.
        if size > MAX_TEXT_BYTES:
            raise TooLarge(MAX_TEXT_BYTES)
    else:
        raise UnsupportedAttachment("This file type is not supported.")
    return prepare(key, conversation_id, name, staged.read_all(), staged.sha256)


def _refuse_oversized_text(raw: bytes, name: str) -> None:
    """A would-be text file over its limit is refused before it is decoded.

    Decoding up to the 200 MiB upload limit only to refuse at 5 MiB wastes
    the work, so the size is checked first for anything that can only be
    text. A signed file is exempt: its bytes decide its kind, so a video
    named ``.txt`` is a video at any size its own limit allows.
    """
    signed = raw.startswith((JPEG_SIGNATURE, PNG_SIGNATURE, PDF_SIGNATURE)) or (
        video_media_type(raw) is not None
    )
    if not signed and text_media_type(name) is not None and len(raw) > MAX_TEXT_BYTES:
        raise TooLarge(MAX_TEXT_BYTES)
