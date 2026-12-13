"""Desktop video adds H.264 payloads without changing the existing frame header."""

import pytest

from maxd.live.control import Control, KeyFrame, Stop, Watch, parse_control
from maxd.live.desktop_frames import DesktopPicture, desktop_frame, desktop_size, unpack_key_payload
from maxd.live.frames import FrameType, StreamKind, decode_frame, encode_frame
from maxd.live.handoff import Holder


def test_key_frame_carries_config_and_one_access_unit() -> None:
    config = bytes.fromhex("0164001fffe1000267010100026801")
    access_unit = bytes.fromhex("000000026501")
    picture = DesktopPicture(1280, 800, 42, True, config, access_unit, 12.0)
    frame = decode_frame(encode_frame(desktop_frame(picture, 7)))
    assert frame.stream == StreamKind.DESKTOP and frame.frame_type == FrameType.H264_KEY
    assert (frame.sequence, frame.capture_timestamp_ms, frame.width, frame.height) == (
        7,
        42,
        1280,
        800,
    )
    assert frame.payload[:2] == bytes([0, len(config)])
    assert unpack_key_payload(frame.payload) == (config, access_unit)


def test_delta_has_no_configuration_prefix_and_empty_key_is_rejected() -> None:
    access_unit = bytes.fromhex("000000024101")
    delta = desktop_frame(DesktopPicture(640, 400, 40, False, b"", access_unit, 3.0), 2)
    assert delta.frame_type == FrameType.H264_DELTA
    assert delta.payload == access_unit
    with pytest.raises(ValueError):
        unpack_key_payload(b"\x00\x10\x02")
    with pytest.raises(ValueError):
        desktop_frame(DesktopPicture(640, 400, 41, True, b"", access_unit, 3.0), 3)


def test_each_watch_selects_one_kind_and_validates_dimensions() -> None:
    assert parse_control({"watch": "browser"}) == Watch(StreamKind.BROWSER, 1280, 800)
    assert parse_control({"watch": "desktop", "max_width": 900}) == Watch(
        StreamKind.DESKTOP,
        900,
        800,
    )
    assert isinstance(parse_control({"request_key_frame": True}), KeyFrame)
    assert isinstance(parse_control({"stop": True}), Stop)
    for invalid in (
        {"watch": "desktop", "max_width": True},
        {"watch": "browser", "stop": True},
        {"watch": "wireless"},
    ):
        assert isinstance(parse_control(invalid), str)


def test_control_names_one_holder_and_one_run() -> None:
    assert parse_control({"control": "owner", "run_id": "r1"}) == Control(Holder.OWNER, "r1")
    assert parse_control({"control": "agent", "run_id": "r1"}) == Control(Holder.AGENT, "r1")
    for invalid in (
        {"control": "owner"},
        {"control": "phone", "run_id": "r1"},
        {"control": "owner", "run_id": "../r1"},
        {"control": "owner", "run_id": "r1", "watch": "browser"},
    ):
        assert isinstance(parse_control(invalid), str)


def test_large_and_tall_displays_fit_even_native_encoding_limits() -> None:
    assert desktop_size((4000, 2500), (999999, 999999)) == (1280, 800)
    assert desktop_size((1000, 2000), (800, 800)) == (400, 800)
    assert desktop_size((119, 65), (1280, 800)) == (118, 64)
