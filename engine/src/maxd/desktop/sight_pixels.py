"""Redact a capture before passing it to OCR or encoding it for the model."""

import io
from collections.abc import Callable, Iterable

from PIL import Image

from maxd.desktop.service import DesktopError
from maxd.desktop.sight import MAX_EDGE, Picture, TextLine, pixel_mask
from maxd.desktop.view.nodes import Frame

_MAX_JPEG_BYTES = 2_500_000


def picture_from_pixels(
    image: Image.Image,
    area: Frame,
    masks: Iterable[Frame],
    read_text: Callable[[Image.Image], tuple[TextLine, ...]] | None,
) -> Picture:
    """Only the redacted pixels leave this function, even when OCR fails."""
    safe = image.convert("RGB")
    if min(safe.size) < 1 or max(safe.size) > MAX_EDGE:
        raise DesktopError("The Mac returned an unexpected screenshot size.")
    for hidden in masks:
        if pixels := pixel_mask(area, hidden, safe.size):
            safe.paste((0, 0, 0), pixels)
    try:
        lines = read_text(safe) if read_text is not None else ()
        ocr_available = True
    except DesktopError:
        lines = ()
        ocr_available = False
    buffer = io.BytesIO()
    safe.save(buffer, "JPEG", quality=82)
    data = buffer.getvalue()
    if len(data) > _MAX_JPEG_BYTES:
        raise DesktopError("This screenshot is too large to return.")
    return Picture(data, area, safe.width, safe.height, lines, ocr_available)
