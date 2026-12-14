"""Validate one uploaded file and produce what the store keeps.

The engine is the authority on every limit (docs/composer-attachments.md,
"Limits"): it sniffs the type from the bytes, checks the size and page
bounds, decodes a text file, reads an image's dimensions, and rewrites an
image without its metadata. The client checks the same things first, so this
step normally finds nothing to refuse.
"""

from maxd.attachments.image import image_size, strip_metadata
from maxd.attachments.limits import (
    MAX_IMAGE_BYTES,
    MAX_IMAGE_EDGE,
    MAX_PDF_PAGES,
    MAX_TEXT_BYTES,
)
from maxd.attachments.pdf import pdf_page_count
from maxd.attachments.records import PreparedAttachment
from maxd.attachments.sniff import (
    JPEG_SIGNATURE,
    PDF_SIGNATURE,
    PNG_SIGNATURE,
    media_type,
    sniff_kind,
    text_media_type,
)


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
            width, height = image_size(raw)
            if max(width, height) > MAX_IMAGE_EDGE:
                raise ImageTooLarge(width, height, MAX_IMAGE_EDGE)
            data = strip_metadata(raw)
            if len(data) > MAX_IMAGE_BYTES:
                raise TooLarge(MAX_IMAGE_BYTES)
        case "pdf":
            page_count = pdf_page_count(raw)
            if page_count > MAX_PDF_PAGES:
                raise TooManyPages(page_count, MAX_PDF_PAGES)
        case "text":
            # The size was checked before sniff_kind decoded the text.
            pass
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
        data=data,
    )


def _refuse_oversized_text(raw: bytes, name: str) -> None:
    """A would-be text file over its limit is refused before it is decoded.

    Decoding up to the 20 MiB upload limit only to refuse at 5 MiB wastes the
    work, so the size is checked first for anything that can only be text.
    """
    signed = raw.startswith((JPEG_SIGNATURE, PNG_SIGNATURE, PDF_SIGNATURE))
    if not signed and text_media_type(name) is not None and len(raw) > MAX_TEXT_BYTES:
        raise TooLarge(MAX_TEXT_BYTES)
