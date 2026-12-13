"""Typed commands for one authenticated live-view connection."""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from maxd.live.frames import StreamKind
from maxd.live.handoff import Holder

#: One run id, as the engine mints them; a client may pick the page to watch.
_RUN_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


@dataclass(frozen=True, slots=True)
class Watch:
    kind: StreamKind
    width: int
    height: int
    #: Which run's page to follow; ``None`` follows the newest run with a page.
    run_id: str | None = None


@dataclass(frozen=True, slots=True)
class Stop:
    pass


@dataclass(frozen=True, slots=True)
class KeyFrame:
    pass


@dataclass(frozen=True, slots=True)
class DesktopAck:
    sequence: object


@dataclass(frozen=True, slots=True)
class Control:
    """Hand control of one run to the owner, or back to the agent.

    Sending taps is not part of it: the owner acts in the Mac's own window.
    """

    holder: Holder
    run_id: str


def _parse_handoff(fields: Mapping[str, object]) -> Control | str:
    holder = fields.get("control")
    run_id = fields.get("run_id")
    if set(fields) != {"control", "run_id"} or holder not in ("owner", "agent"):
        return 'expected {"control": "owner" or "agent", "run_id": run id}'
    if not isinstance(run_id, str) or _RUN_ID.fullmatch(run_id) is None:
        return "run_id must be one run id"
    return Control(Holder(holder), run_id)


def parse_control(
    fields: Mapping[str, object],
) -> Watch | Stop | KeyFrame | DesktopAck | Control | str:
    watch = fields.get("watch")
    stop = fields.get("stop") is True
    key = fields.get("request_key_frame") is True
    if "desktop_ack" in fields:
        return DesktopAck(fields["desktop_ack"] if len(fields) == 1 else None)
    if "control" in fields:
        return _parse_handoff(fields)
    if sum((watch is not None, stop, key)) != 1:
        return "expected watch browser, watch desktop, request key frame, stop, or control"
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
    run_id = fields.get("run_id")
    if run_id is not None and (not isinstance(run_id, str) or _RUN_ID.fullmatch(run_id) is None):
        return "run_id must be one run id"
    return Watch(kind, width, height, run_id)
