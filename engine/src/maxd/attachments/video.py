"""A stored video's dimensions and duration, from its box headers.

Headers are walked by seeking (task 871), so an ``mdat`` of any size
is skipped and only ``mvhd``/``tkhd`` payloads are read. Malformed,
truncated or missing reads as no metadata, never a failed listing; a
file that cannot be read is logged as a warning, never dropped silently.
"""

import logging
import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

logger = logging.getLogger(__name__)

_MAX_PAYLOAD = 1 << 20


@dataclass(frozen=True, slots=True)
class VideoMetadata:
    """What the headers said; each field null when they did not."""

    width: int | None
    height: int | None
    duration_seconds: float | None


_NONE = VideoMetadata(None, None, None)


def _boxes(handle: BinaryIO, start: int, end: int) -> Iterator[tuple[bytes, int, int]]:
    """Yield ``(kind, payload_start, payload_end)`` for boxes in a span."""
    offset = start
    while offset + 8 <= end:
        handle.seek(offset)
        header = handle.read(8)
        if len(header) < 8:
            return
        size, kind = struct.unpack(">I4s", header)
        payload = offset + 8
        if size == 1:  # A 64-bit largesize follows the kind.
            raw = handle.read(8)
            if len(raw) < 8:
                return
            size, payload = struct.unpack(">Q", raw)[0], payload + 8
        elif size == 0:  # The box runs to the end of its span.
            size = end - offset
        if size < payload - offset or offset + size > end:
            return
        yield kind, payload, offset + size
        offset += size


def _payload(handle: BinaryIO, start: int, end: int) -> bytes | None:
    if end - start > _MAX_PAYLOAD:
        return None
    handle.seek(start)
    data = handle.read(end - start)
    return data if len(data) == end - start else None


def _duration(data: bytes) -> float | None:
    """``mvhd`` timescale and duration, version 0 or 1."""
    if data[:1] == b"\x01" and len(data) >= 32:
        timescale, duration = struct.unpack_from(">IQ", data, 20)
    elif data[:1] == b"\x00" and len(data) >= 20:
        timescale, duration = struct.unpack_from(">II", data, 12)
    else:
        return None
    return duration / timescale if timescale and duration else None


def _track_size(data: bytes) -> tuple[int, int] | None:
    """``tkhd`` ends with width and height as 16.16 fixed point."""
    if len(data) < 8:
        return None
    width, height = struct.unpack_from(">II", data, len(data) - 8)
    width, height = width >> 16, height >> 16
    return (width, height) if width > 0 and height > 0 else None


def probe_video(path: Path) -> VideoMetadata:
    """The video at ``path`` as its headers describe it, or no metadata."""
    try:
        with path.open("rb") as handle:
            for kind, start, stop in _boxes(handle, 0, handle.seek(0, 2)):
                if kind == b"moov":
                    return _moov(handle, start, stop)
    except OSError as error:
        logger.warning(
            "library_video_probe_failed",
            extra={"attachment": path.name, "error": str(error)},
        )
    return _NONE


def _moov(handle: BinaryIO, start: int, end: int) -> VideoMetadata:
    duration: float | None = None
    best: tuple[int, int] | None = None
    for kind, box_start, box_end in _boxes(handle, start, end):
        if kind == b"mvhd":
            data = _payload(handle, box_start, box_end)
            duration = _duration(data) if data is not None else None
        elif kind == b"trak":
            for child, child_start, child_end in _boxes(handle, box_start, box_end):
                data = _payload(handle, child_start, child_end) if child == b"tkhd" else None
                size = _track_size(data) if data is not None else None
                # The picture track is the largest; an audio track is 0x0.
                if size is not None and (best is None or size[0] * size[1] > best[0] * best[1]):
                    best = size
    width, height = best if best is not None else (None, None)
    return VideoMetadata(width, height, duration)
