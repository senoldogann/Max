"""Live view: binary frames and the browser screencast adapter."""

from maxd.live.browser import BrowserIdle, BrowserLiveHub, LiveSubscription, LiveSubscriptionClosed
from maxd.live.frames import (
    HEADER_SIZE,
    MAGIC_VERSION,
    FrameType,
    LiveFrame,
    StreamKind,
    decode_frame,
    encode_frame,
)

__all__ = [
    "HEADER_SIZE",
    "MAGIC_VERSION",
    "BrowserIdle",
    "BrowserLiveHub",
    "FrameType",
    "LiveFrame",
    "LiveSubscription",
    "LiveSubscriptionClosed",
    "StreamKind",
    "decode_frame",
    "encode_frame",
]
