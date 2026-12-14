"""The live-socket message models are the wire shapes the route uses (task 391).

Client examples the app sends validate against their model and parse
to the same command as before the models; refused examples keep
their refusal. Server models dump to the exact JSON objects the
socket sent as plain dicts.
"""

import pytest
from pydantic import ValidationError

from maxd.live.control import Control, DesktopAck, Input, KeyFrame, Stop, Watch, parse_control
from maxd.live.frames import StreamKind
from maxd.live.handoff import Holder
from maxd.live.messages import (
    LiveBrowserIdleMessage,
    LiveDesktopAckMessage,
    LiveErrorMessage,
    LiveHandOverMessage,
    LiveHandOverReplyMessage,
    LiveInputMessage,
    LiveKeyFrameMessage,
    LiveStopMessage,
    LiveTokenMessage,
    LiveVersionMismatchMessage,
    LiveWatchMessage,
)


def test_client_messages_the_app_sends_validate_and_parse() -> None:
    assert LiveTokenMessage.model_validate({"token": "secret"}).token == "secret"
    watch = {"watch": "desktop", "max_width": 900, "max_height": 600}
    assert LiveWatchMessage.model_validate(watch).max_width == 900
    assert parse_control(watch) == Watch(StreamKind.DESKTOP, 900, 600)
    assert LiveStopMessage.model_validate({"stop": True}).stop is True
    assert isinstance(parse_control({"stop": True}), Stop)
    assert LiveKeyFrameMessage.model_validate({"request_key_frame": True}).request_key_frame
    assert isinstance(parse_control({"request_key_frame": True}), KeyFrame)
    assert LiveDesktopAckMessage.model_validate({"desktop_ack": 42}).desktop_ack == 42
    assert parse_control({"desktop_ack": 42}) == DesktopAck(42)
    hand_over = {"control": "owner", "run_id": "r1"}
    assert LiveHandOverMessage.model_validate(hand_over).control is Holder.OWNER
    assert parse_control(hand_over) == Control(Holder.OWNER, "r1")
    finish = {"control": "owner", "run_id": "r1", "finish_step": True}
    assert LiveHandOverMessage.model_validate(finish).finish_step is True
    assert parse_control(finish) == Control(Holder.OWNER, "r1", finish_step=True)
    batch = {"input": [{"kind": "key", "key": "Enter"}], "run_id": "r1"}
    assert LiveInputMessage.model_validate(batch).run_id == "r1"
    parsed = parse_control(batch)
    assert isinstance(parsed, Input) and parsed.run_id == "r1"
    assert [event.kind for event in parsed.batch.events] == ["key"]


def test_refused_client_messages_keep_their_refusal() -> None:
    refused: tuple[dict[str, object], ...] = (
        {"watch": "wireless"},
        {"watch": "browser", "max_width": 0},
        {"watch": "browser", "max_width": 900.0},
        {"watch": "desktop", "max_width": 1},
        {"watch": "browser", "run_id": "../r1"},
        {"control": "owner"},
        {"control": "phone", "run_id": "r1"},
        {"control": "owner", "run_id": "r1", "watch": "browser"},
        {"control": "agent", "run_id": "r1", "finish_step": True},
        {"control": "owner", "run_id": "r1", "finish_step": 1},
        {"input": [], "run_id": "r1"},
        {"input": [{"kind": "key", "key": "Enter"}]},
        {"input": [{"kind": "key", "key": "Enter"}], "run_id": "../r1"},
        {"input": [{"kind": "teleport"}], "run_id": "r1"},
    )
    for invalid in refused:
        assert isinstance(parse_control(invalid), str), invalid
    # A malformed ack still closes the socket rather than answering.
    for invalid_ack in ({"desktop_ack": "42"}, {"desktop_ack": -1}, {"desktop_ack": 1, "x": 2}):
        assert parse_control(invalid_ack) == DesktopAck(None), invalid_ack
    with pytest.raises(ValidationError):
        LiveTokenMessage.model_validate({"token": 42})


def test_server_messages_dump_to_the_wire_objects() -> None:
    assert LiveBrowserIdleMessage(browser_idle=True).model_dump(exclude_none=True) == {
        "browser_idle": True
    }
    assert LiveHandOverReplyMessage(control=Holder.OWNER, run_id="r1").model_dump(
        exclude_none=True
    ) == {"control": "owner", "run_id": "r1"}
    assert LiveErrorMessage(error="browser unavailable").model_dump(exclude_none=True) == {
        "error": "browser unavailable"
    }
    assert LiveErrorMessage(
        code="screen_recording_required", error="Desktop is unavailable."
    ).model_dump(exclude_none=True) == {
        "code": "screen_recording_required",
        "error": "Desktop is unavailable.",
    }
    assert LiveVersionMismatchMessage(
        code="api_version_mismatch", error="Update Max.", api_version=3
    ).model_dump(exclude_none=True) == {
        "code": "api_version_mismatch",
        "error": "Update Max.",
        "api_version": 3,
    }
