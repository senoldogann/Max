"""Typed commands for one authenticated live-view connection."""

import re
from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from maxd.live.frames import StreamKind
from maxd.live.handoff import Holder
from maxd.live.remote_input import InputBatch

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

    ``finish_step`` marks a take-over where the owner finishes the
    current step themselves in the live view; handing back
    then lets the run continue from the page as the owner left it.
    """

    holder: Holder
    run_id: str
    finish_step: bool = False


@dataclass(frozen=True, slots=True)
class Input:
    """One batch of the owner's pointer, wheel and key events for a held
    run's page, in the order they happened."""

    run_id: str
    batch: InputBatch


def _run_id(fields: Mapping[str, object]) -> str | None:
    run_id = fields.get("run_id")
    if not isinstance(run_id, str) or _RUN_ID.fullmatch(run_id) is None:
        return None
    return run_id


def _parse_handoff(fields: Mapping[str, object]) -> Control | str:
    holder = fields.get("control")
    finish_step = fields.get("finish_step", False)
    if (
        set(fields) not in ({"control", "run_id"}, {"control", "run_id", "finish_step"})
        or holder not in ("owner", "agent")
        or (finish_step is not True and finish_step is not False)
        or (finish_step and holder != "owner")
    ):
        return 'expected {"control": "owner" or "agent", "run_id": run id}'
    run_id = _run_id(fields)
    if run_id is None:
        return "run_id must be one run id"
    return Control(Holder(holder), run_id, finish_step)


def _parse_input(fields: Mapping[str, object]) -> Input | str:
    # The error names no event and echoes nothing typed: a refused batch
    # is refused whole, and only its shape is wrong.
    if set(fields) != {"input", "run_id"}:
        return 'expected {"input": [events], "run_id": run id}'
    run_id = _run_id(fields)
    if run_id is None:
        return "run_id must be one run id"
    try:
        batch = InputBatch.model_validate({"events": fields["input"]})
    except ValidationError:
        return "input must be a batch of pointer, wheel and key events"
    return Input(run_id, batch)


def parse_control(
    fields: Mapping[str, object],
) -> Watch | Stop | KeyFrame | DesktopAck | Control | Input | str:
    watch = fields.get("watch")
    stop = fields.get("stop") is True
    key = fields.get("request_key_frame") is True
    if "desktop_ack" in fields:
        return DesktopAck(fields["desktop_ack"] if len(fields) == 1 else None)
    if "control" in fields:
        return _parse_handoff(fields)
    if "input" in fields:
        return _parse_input(fields)
    if sum((watch is not None, stop, key)) != 1:
        return "expected watch browser, watch desktop, request key frame, stop, control, or input"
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
