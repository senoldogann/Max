"""Typed commands for one authenticated live-view connection.

The wire shapes are the models in ``maxd.live.messages`` (task 391);
this module keeps the dispatch between them and the error sentence
each refusal answers with, which the models alone cannot express:
exactly one command per message, and a bad desktop ack closing the
socket instead of answering an error.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from maxd.live.frames import StreamKind
from maxd.live.handoff import Holder
from maxd.live.messages import (
    LiveDesktopAckMessage,
    LiveHandOverMessage,
    LiveInputMessage,
    LivePresenceMessage,
    LiveWatchMessage,
)
from maxd.live.remote_input import InputBatch


@dataclass(frozen=True, slots=True)
class Watch:
    kind: StreamKind
    width: int
    height: int
    #: Which run's page to follow; ``None`` follows the newest run with a page.
    run_id: str | None = None


@dataclass(frozen=True, slots=True)
class Presence:
    """The client reports itself in the foreground, or out of it."""

    foreground: bool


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


def _parse_handoff(fields: Mapping[str, object]) -> Control | str:
    try:
        message = LiveHandOverMessage.model_validate(fields)
    except ValidationError:
        # Only the run id is wrong keeps its own sentence; a wrong key
        # set, holder or finish_step is the shape sentence, as before
        # the models.
        finish_step = fields.get("finish_step", False)
        if (
            set(fields) in ({"control", "run_id"}, {"control", "run_id", "finish_step"})
            and fields.get("control") in ("owner", "agent")
            and (finish_step is True or finish_step is False)
            and not (finish_step and fields.get("control") != "owner")
        ):
            return "run_id must be one run id"
        return 'expected {"control": "owner" or "agent", "run_id": run id}'
    return Control(message.control, message.run_id, message.finish_step)


def _parse_input(fields: Mapping[str, object]) -> Input | str:
    # The error names no event and echoes nothing typed: a refused batch
    # is refused whole, and only its shape is wrong.
    if set(fields) != {"input", "run_id"}:
        return 'expected {"input": [events], "run_id": run id}'
    try:
        message = LiveInputMessage.model_validate(fields)
    except ValidationError as error:
        # The run id was checked before the batch, so a message wrong
        # in both keeps the run-id sentence.
        wrong = {str(item["loc"][0]) for item in error.errors() if item["loc"]}
        if "run_id" in wrong:
            return "run_id must be one run id"
        return "input must be a batch of pointer, wheel and key events"
    return Input(message.run_id, InputBatch(events=message.input))


def _parse_watch(fields: Mapping[str, object]) -> Watch | str:
    try:
        message = LiveWatchMessage.model_validate(fields)
    except ValidationError as error:
        # The sentences keep their pre-model priority: the stream
        # kind first, then the dimensions, then the run id.
        wrong = {str(item["loc"][0]) for item in error.errors() if item["loc"]}
        if "watch" in wrong:
            return "expected watch browser or watch desktop"
        if wrong & {"max_width", "max_height"}:
            return "max_width and max_height must be positive integers"
        width, height = fields.get("max_width", 1280), fields.get("max_height", 800)
        if (
            fields.get("watch") == "desktop"
            and type(width) is int
            and type(height) is int
            and min(width, height) < 2
        ):
            # The desktop floor was checked before the run id, so a
            # message wrong in both keeps the desktop sentence.
            return "desktop dimensions must be at least two pixels"
        return "run_id must be one run id"
    kind = StreamKind.BROWSER if message.watch == "browser" else StreamKind.DESKTOP
    if kind is StreamKind.DESKTOP and min(message.max_width, message.max_height) < 2:
        return "desktop dimensions must be at least two pixels"
    return Watch(kind, message.max_width, message.max_height, message.run_id)


def parse_control(
    fields: Mapping[str, object],
) -> Watch | Presence | Stop | KeyFrame | DesktopAck | Control | Input | str:
    watch = fields.get("watch")
    stop = fields.get("stop") is True
    key = fields.get("request_key_frame") is True
    if "presence" in fields:
        try:
            message = LivePresenceMessage.model_validate(fields)
        except ValidationError:
            return 'expected {"presence": "foreground" or "background"}'
        return Presence(message.presence == "foreground")
    if "desktop_ack" in fields:
        try:
            ack = LiveDesktopAckMessage.model_validate(fields)
        except ValidationError:
            # A malformed ack is still an ack: the route closes the
            # socket on it instead of answering an error, as before.
            return DesktopAck(None)
        return DesktopAck(ack.desktop_ack)
    if "control" in fields:
        return _parse_handoff(fields)
    if "input" in fields:
        return _parse_input(fields)
    if sum((watch is not None, stop, key)) != 1:
        return (
            "expected watch browser, watch desktop, request key frame, "
            "stop, control, input, or presence"
        )
    if stop:
        return Stop()
    if key:
        return KeyFrame()
    return _parse_watch(fields)
