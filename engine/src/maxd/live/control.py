"""Typed commands for one authenticated live-view connection."""

from collections.abc import Mapping
from dataclasses import dataclass

from maxd.live.frames import StreamKind


@dataclass(frozen=True, slots=True)
class Watch:
    kind: StreamKind
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class Stop:
    pass


@dataclass(frozen=True, slots=True)
class KeyFrame:
    pass


@dataclass(frozen=True, slots=True)
class DesktopAck:
    sequence: object


def parse_control(fields: Mapping[str, object]) -> Watch | Stop | KeyFrame | DesktopAck | str:
    watch = fields.get("watch")
    stop = fields.get("stop") is True
    key = fields.get("request_key_frame") is True
    if "desktop_ack" in fields:
        return DesktopAck(fields["desktop_ack"] if len(fields) == 1 else None)
    if sum((watch is not None, stop, key)) != 1:
        return "expected watch browser, watch desktop, request key frame, or stop"
    if stop:
        return Stop()
    if key:
        return KeyFrame()
    match watch:
        case "browser":
            kind = StreamKind.BROWSER
        case "desktop":
            kind = StreamKind.DESKTOP
        case _:
            return "expected watch browser or watch desktop"
    width = fields.get("max_width", 1280)
    height = fields.get("max_height", 800)
    if type(width) is not int or type(height) is not int or min(width, height) < 1:
        return "max_width and max_height must be positive integers"
    if kind is StreamKind.DESKTOP and min(width, height) < 2:
        return "desktop dimensions must be at least two pixels"
    return Watch(kind, width, height)
