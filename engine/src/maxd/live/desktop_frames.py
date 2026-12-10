"""Desktop wire payloads on Max's existing 32-byte live frame header."""

import struct
from dataclasses import dataclass

from maxd.live.frames import FrameType, LiveFrame, StreamKind

_CONFIG_LENGTH = struct.Struct(">H")


@dataclass(frozen=True, slots=True)
class DesktopPicture:
    width: int
    height: int
    timestamp_ms: int
    key: bool
    config: bytes
    avcc: bytes
    encode_ms: float


def desktop_frame(picture: DesktopPicture, sequence: int) -> LiveFrame:
    if not picture.avcc:
        raise ValueError("Desktop frame is empty.")
    if picture.key:
        if not 1 <= len(picture.config) <= 65535:
            raise ValueError("An H.264 key frame requires its decoder configuration.")
        payload = _CONFIG_LENGTH.pack(len(picture.config)) + picture.config + picture.avcc
    else:
        payload = picture.avcc
    return LiveFrame(
        StreamKind.DESKTOP,
        FrameType.H264_KEY if picture.key else FrameType.H264_DELTA,
        sequence,
        picture.timestamp_ms,
        picture.width,
        picture.height,
        payload,
    )


def unpack_key_payload(payload: bytes) -> tuple[bytes, bytes]:
    """Split a key payload into the avcC record and length-prefixed access unit."""
    if len(payload) < _CONFIG_LENGTH.size:
        raise ValueError("Desktop key payload has no configuration length.")
    end = _CONFIG_LENGTH.size + _CONFIG_LENGTH.unpack_from(payload)[0]
    if not _CONFIG_LENGTH.size < end < len(payload):
        raise ValueError("Desktop key payload has no configuration or access unit.")
    return payload[_CONFIG_LENGTH.size : end], payload[end:]


def desktop_size(pixels: tuple[int, int], maximum: tuple[int, int]) -> tuple[int, int]:
    """Fit the display to the watch bounds and encoder cap, preserving aspect ratio."""
    width, height = pixels
    scale = min(1.0, min(maximum[0], 1280) / width, min(maximum[1], 800) / height)
    return max(2, int(width * scale) & ~1), max(2, int(height * scale) & ~1)
