"""The binary live-view frame format (pure; the Swift side mirrors this).

One WebSocket message is one frame: a fixed 32-byte header, then the payload.
All integers are big-endian (network order).

======  ====  ================================================================
offset  size  field
======  ====  ================================================================
0       1     magic/version: always ``0x4D`` (``M``, format version 1)
1       1     stream kind: 1 = browser, 2 = desktop
2       1     frame type: 1 = jpeg, 2 = h264_key, 3 = h264_delta
3       1     reserved: always 0; decoders reject anything else
4       8     sequence: unsigned, monotonic within one stream
12      8     capture timestamp: unsigned milliseconds since the Unix epoch
20      4     width: unsigned pixels, at least 1
24      4     height: unsigned pixels, at least 1
28      4     payload length: unsigned bytes following the header
32      ...   payload (a JPEG image, or one H.264 access unit)
======  ====  ================================================================
"""

import struct
from dataclasses import dataclass
from enum import IntEnum

MAGIC_VERSION = 0x4D
HEADER_SIZE = 32

_HEADER = struct.Struct(">BBBBQQIII")
_MAX_U64 = 2**64 - 1
_MAX_U32 = 2**32 - 1


class StreamKind(IntEnum):
    """Which live stream a frame belongs to."""

    BROWSER = 1
    DESKTOP = 2


class FrameType(IntEnum):
    """How the payload is encoded."""

    JPEG = 1
    H264_KEY = 2
    H264_DELTA = 3


@dataclass(frozen=True, slots=True)
class LiveFrame:
    """One live-view frame: header fields plus the encoded payload."""

    stream: StreamKind
    frame_type: FrameType
    sequence: int
    capture_timestamp_ms: int
    width: int
    height: int
    payload: bytes


def _require_range(name: str, value: int, low: int, high: int) -> None:
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}, got {value}")


def encode_frame(frame: LiveFrame) -> bytes:
    """Encode ``frame`` as one binary WebSocket message."""
    _require_range("sequence", frame.sequence, 0, _MAX_U64)
    _require_range("capture_timestamp_ms", frame.capture_timestamp_ms, 0, _MAX_U64)
    _require_range("width", frame.width, 1, _MAX_U32)
    _require_range("height", frame.height, 1, _MAX_U32)
    _require_range("payload length", len(frame.payload), 0, _MAX_U32)
    header = _HEADER.pack(
        MAGIC_VERSION,
        int(frame.stream),
        int(frame.frame_type),
        0,
        frame.sequence,
        frame.capture_timestamp_ms,
        frame.width,
        frame.height,
        len(frame.payload),
    )
    return header + frame.payload


def decode_frame(data: bytes) -> LiveFrame:
    """Decode one binary WebSocket message, rejecting anything malformed."""
    if len(data) < HEADER_SIZE:
        raise ValueError(f"frame is {len(data)} bytes, shorter than the {HEADER_SIZE}-byte header")
    (
        magic,
        stream,
        frame_type,
        reserved,
        sequence,
        capture_timestamp_ms,
        width,
        height,
        payload_length,
    ) = _HEADER.unpack_from(data)
    if magic != MAGIC_VERSION:
        raise ValueError(f"bad magic/version byte {magic:#04x}, expected {MAGIC_VERSION:#04x}")
    if reserved != 0:
        raise ValueError(f"reserved byte must be 0, got {reserved}")
    try:
        stream_kind = StreamKind(stream)
    except ValueError:
        raise ValueError(f"unknown stream kind {stream}") from None
    try:
        kind = FrameType(frame_type)
    except ValueError:
        raise ValueError(f"unknown frame type {frame_type}") from None
    _require_range("width", width, 1, _MAX_U32)
    _require_range("height", height, 1, _MAX_U32)
    payload = data[HEADER_SIZE:]
    if len(payload) != payload_length:
        raise ValueError(f"payload is {len(payload)} bytes, header says {payload_length}")
    return LiveFrame(
        stream=stream_kind,
        frame_type=kind,
        sequence=sequence,
        capture_timestamp_ms=capture_timestamp_ms,
        width=width,
        height=height,
        payload=payload,
    )
