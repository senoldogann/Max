"""Redact a capture before passing it to OCR or encoding it for the model."""

import io
from collections.abc import Callable, Iterable
from math import isfinite

from PIL import Image

from maxd.desktop.errors import DesktopError
from maxd.desktop.sight import MAX_EDGE, Picture, TextLine, pixel_mask, valid_frame
from maxd.desktop.view.nodes import Frame

_MAX_JPEG_BYTES = 2_500_000


def _check_bounds(frame: Frame) -> None:
    if not valid_frame(frame) or not (
        isfinite(frame.x + frame.width) and isfinite(frame.y + frame.height)
    ):
        raise DesktopError("The Mac returned invalid screen bounds.")


def picture_from_pixels(
    image: Image.Image,
    area: Frame,
    masks: Iterable[Frame],
    read_text: Callable[[Image.Image], tuple[TextLine, ...]] | None,
) -> Picture:
    """Only the redacted pixels leave this function, even when OCR fails."""
    if min(image.size) < 1 or max(image.size) > MAX_EDGE:
        raise DesktopError("The Mac returned an unexpected screenshot size.")
    _check_bounds(area)
    with image.convert("RGB") as safe:
        for hidden in masks:
            _check_bounds(hidden)
            if pixels := pixel_mask(area, hidden, safe.size):
                safe.paste((0, 0, 0), pixels)
        lines, available = _read_redacted(safe, read_text)
        with io.BytesIO() as buffer:
            safe.save(buffer, "JPEG", quality=82)
            data = buffer.getvalue()
        if len(data) > _MAX_JPEG_BYTES:
            raise DesktopError("This screenshot is too large to return.")
        return Picture(data, area, safe.width, safe.height, lines, available)


def _read_redacted(
    safe: Image.Image, read_text: Callable[[Image.Image], tuple[TextLine, ...]] | None
) -> tuple[tuple[TextLine, ...], bool]:
    if read_text is None:
        return (), False
    try:
        return read_text(safe), True
    except DesktopError:
        return (), False
