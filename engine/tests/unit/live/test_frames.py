"""Unit tests: the binary live frame format and the newest-frame mailbox."""

import asyncio

import pytest

from maxd.live import (
    HEADER_SIZE,
    MAGIC_VERSION,
    FrameType,
    LiveFrame,
    StreamKind,
    decode_frame,
    encode_frame,
)
from maxd.live.browser import LiveSubscription


def test_round_trip_browser_jpeg() -> None:
    frame = LiveFrame(
        stream=StreamKind.BROWSER,
        frame_type=FrameType.JPEG,
        sequence=42,
        capture_timestamp_ms=1_700_000_000_123,
        width=1280,
        height=800,
        payload=b"\xff\xd8jpeg-bytes\xff\xd9",
    )
    encoded = encode_frame(frame)
    assert len(encoded) == HEADER_SIZE + len(frame.payload)
    assert encoded[0] == MAGIC_VERSION
    assert encoded[1] == 1
    assert encoded[2] == 1
    assert encoded[3] == 0
    assert decode_frame(encoded) == frame


@pytest.mark.parametrize(
    ("stream", "frame_type"),
    [
        (StreamKind.BROWSER, FrameType.JPEG),
        (StreamKind.DESKTOP, FrameType.H264_KEY),
        (StreamKind.DESKTOP, FrameType.H264_DELTA),
    ],
)
def test_round_trip_stream_and_type(stream: StreamKind, frame_type: FrameType) -> None:
    frame = LiveFrame(stream, frame_type, 2**64 - 1, 0, 1, 1, b"")
    assert decode_frame(encode_frame(frame)) == frame


def test_decode_rejects_malformed_frames() -> None:
    good = encode_frame(LiveFrame(StreamKind.BROWSER, FrameType.JPEG, 1, 2, 3, 4, b"abc"))
    with pytest.raises(ValueError, match="shorter"):
        decode_frame(good[: HEADER_SIZE - 1])
    with pytest.raises(ValueError, match="magic"):
        decode_frame(bytes([0]) + good[1:])
    with pytest.raises(ValueError, match="reserved"):
        decode_frame(good[:3] + bytes([1]) + good[4:])
    with pytest.raises(ValueError, match="stream kind"):
        decode_frame(good[:1] + bytes([9]) + good[2:])
    with pytest.raises(ValueError, match="frame type"):
        decode_frame(good[:2] + bytes([9]) + good[3:])
    with pytest.raises(ValueError, match="payload is"):
        decode_frame(good + b"extra")
    with pytest.raises(ValueError, match="payload is"):
        decode_frame(good[:-1])


def test_encode_rejects_out_of_range_fields() -> None:
    with pytest.raises(ValueError, match="sequence"):
        encode_frame(LiveFrame(StreamKind.BROWSER, FrameType.JPEG, -1, 0, 1, 1, b""))
    with pytest.raises(ValueError, match="width"):
        encode_frame(LiveFrame(StreamKind.BROWSER, FrameType.JPEG, 0, 0, 0, 1, b""))
    with pytest.raises(ValueError, match="height"):
        encode_frame(LiveFrame(StreamKind.BROWSER, FrameType.JPEG, 0, 0, 1, 0, b""))


def test_subscription_keeps_only_newest_frame() -> None:
    async def run() -> None:
        subscription = LiveSubscription()
        subscription.offer(b"old")
        subscription.offer(b"newer")
        subscription.offer(b"newest")
        assert await subscription.get() == b"newest"

    asyncio.run(run())
