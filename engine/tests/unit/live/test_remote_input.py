"""The owner clicks and types into the held page from the apps.

The event model and counts are ported from Dot's ``remote_input.py``
(c72dfdb3e); Max dispatches through raw CDP ``Input.dispatch*`` calls,
pinned here against a fake CDP session. Nothing typed is kept: the
tally holds counts only, refusals echo no input, and the hand-back log
names counts, never text.
"""

import asyncio
import logging
from typing import cast

import pytest
from playwright.async_api import CDPSession
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver import ChromeSession
from maxd.live.browser import BrowserLiveHub
from maxd.live.browser_input import InputUnavailable
from maxd.live.control import Control, Input, parse_control
from maxd.live.handoff import (
    AGENT_CONTROL,
    Holder,
    OwnerControl,
    Surface,
    holder,
    stale_view_refusal,
)
from maxd.live.remote_input import (
    NO_INPUT,
    InputBatch,
    InputTally,
    cdp_calls,
    release_calls,
    tally_after,
)

SECRET = "correct horse battery staple"


def _batch(*events: dict[str, object]) -> InputBatch:
    return InputBatch.model_validate({"events": list(events)})


class FakeCdp:
    """Records CDP commands; answers layout metrics for a 800x600 page."""

    def __init__(self) -> None:
        self.commands: list[tuple[str, dict[str, object]]] = []
        self.detached = False
        self.dead = False

    async def send(
        self, method: str, params: dict[str, object] | None = None
    ) -> dict[str, object] | None:
        if self.dead:
            raise PlaywrightError("Target page, context or browser has been closed")
        self.commands.append((method, params or {}))
        if method == "Page.getLayoutMetrics":
            return {"cssLayoutViewport": {"clientWidth": 800, "clientHeight": 600}}
        return None

    async def detach(self) -> None:
        self.detached = True


class FakeSession:
    """The slice of ChromeSession the input adapter uses."""

    def __init__(self, cdp: FakeCdp) -> None:
        self.cdp = cdp
        self.opened_for: list[str | None] = []

    def live_page(self, run_id: str | None) -> object:
        return object()

    async def new_cdp_session(self, run_id: str | None) -> CDPSession:
        self.opened_for.append(run_id)
        return cast(CDPSession, self.cdp)


def _hub(cdp: FakeCdp) -> tuple[BrowserLiveHub, FakeSession]:
    session = FakeSession(cdp)

    async def provide() -> ChromeSession:
        return cast(ChromeSession, session)

    return BrowserLiveHub(provide), session


def test_pointer_wheel_and_text_map_to_cdp_calls() -> None:
    batch = _batch(
        {"kind": "move", "x": 0.5, "y": 0.25},
        {"kind": "down", "x": 0.5, "y": 0.25, "button": "left", "clicks": 2},
        {"kind": "up", "x": 0.5, "y": 0.25, "button": "left", "clicks": 2},
        {"kind": "wheel", "x": 0.25, "y": 0.5, "dx": 0, "dy": -240},
        {"kind": "text", "text": SECRET},
    )
    assert cdp_calls(batch.events, 800, 600, NO_INPUT) == [
        (
            "Input.dispatchMouseEvent",
            {"type": "mouseMoved", "x": 400.0, "y": 150.0, "buttons": 0},
        ),
        (
            "Input.dispatchMouseEvent",
            {
                "type": "mousePressed",
                "x": 400.0,
                "y": 150.0,
                "button": "left",
                "buttons": 1,
                "clickCount": 2,
            },
        ),
        (
            "Input.dispatchMouseEvent",
            {
                "type": "mouseReleased",
                "x": 400.0,
                "y": 150.0,
                "button": "left",
                "buttons": 0,
                "clickCount": 2,
            },
        ),
        (
            "Input.dispatchMouseEvent",
            {
                "type": "mouseWheel",
                "x": 200.0,
                "y": 300.0,
                "deltaX": 0.0,
                "deltaY": -240.0,
                "buttons": 0,
            },
        ),
        ("Input.insertText", {"text": SECRET}),
    ]
    assert tally_after(NO_INPUT, batch.events) == InputTally(
        clicks=1, scrolls=1, typed=True, buttons_down=frozenset()
    )


def test_key_chords_map_to_dispatch_key_event() -> None:
    batch = _batch(
        {"kind": "key", "key": "Enter"},
        {"kind": "key", "key": "Meta+a"},
        {"kind": "key", "key": "Shift+Tab"},
        {"kind": "key", "key": "a"},
    )
    calls = cdp_calls(batch.events, 800, 600, NO_INPUT)
    downs = [params for _, params in calls if params["type"] == "keyDown"]
    assert [(p["key"], p["code"], p["modifiers"]) for p in downs] == [
        ("Enter", "Enter", 0),
        ("a", "KeyA", 4),
        ("Tab", "Tab", 8),
        ("a", "KeyA", 0),
    ]
    # A shortcut never inserts its letter; a plain key and Enter do.
    assert [p.get("text") for p in downs] == ["\r", None, None, "a"]
    assert [params["type"] for _, params in calls] == ["keyDown", "keyUp"] * 4


def test_buttons_still_down_shape_later_batches_and_release() -> None:
    down = _batch({"kind": "down", "x": 0.1, "y": 0.1, "button": "right", "clicks": 1})
    tally = tally_after(NO_INPUT, down.events)
    assert tally.buttons_down == frozenset({"right"})
    move = _batch({"kind": "move", "x": 0.2, "y": 0.2})
    (call,) = cdp_calls(move.events, 800, 600, tally)
    assert call[1]["buttons"] == 2
    assert release_calls(tally.buttons_down) == [
        (
            "Input.dispatchMouseEvent",
            {"type": "mouseReleased", "x": 0.0, "y": 0.0, "button": "right", "buttons": 0},
        )
    ]


def test_parse_input_and_finish_step() -> None:
    parsed = parse_control(
        {"input": [{"kind": "wheel", "x": 0.5, "y": 0.5, "dx": 0, "dy": 120}], "run_id": "r1"}
    )
    assert isinstance(parsed, Input) and parsed.run_id == "r1"
    assert parse_control({"control": "owner", "run_id": "r1", "finish_step": True}) == Control(
        Holder.OWNER, "r1", finish_step=True
    )
    # The finish-step mark is a take-over, never a hand-back.
    assert isinstance(parse_control({"control": "agent", "run_id": "r1", "finish_step": True}), str)
    # A refused batch echoes nothing typed and names no event.
    refused = parse_control(
        {"input": [{"kind": "text", "text": SECRET, "extra": 1}], "run_id": "r1"}
    )
    assert isinstance(refused, str) and SECRET not in refused
    assert isinstance(parse_control({"input": [], "run_id": "r1"}), str)
    assert isinstance(
        parse_control({"input": [{"kind": "key", "key": "NoSuchKey"}], "run_id": "r1"}), str
    )
    # "+" itself has no chord spelling; it travels as text, and a batch
    # naming it as a key is refused whole instead of failing mid-send.
    assert isinstance(parse_control({"input": [{"kind": "key", "key": "+"}], "run_id": "r1"}), str)
    assert isinstance(
        parse_control({"input": [{"kind": "key", "key": "Shift++"}], "run_id": "r1"}), str
    )
    assert isinstance(
        parse_control({"input": [{"kind": "move", "x": 1.5, "y": 0}], "run_id": "r1"}), str
    )


def test_input_only_from_the_holding_connection_and_nothing_is_kept(
    caplog: pytest.LogCaptureFixture,
) -> None:
    control = OwnerControl()
    batch = _batch(
        {"kind": "down", "x": 0.5, "y": 0.5, "button": "left", "clicks": 1},
        {"kind": "text", "text": SECRET},
    )
    # Not held at all, then held by another connection: refused whole.
    assert control.record_input("r1", "phone", batch.events) is None
    control.take_over("r1", "mac", finish_step=True)
    assert control.get("r1").finish_step
    assert control.record_input("r1", "phone", batch.events) is None
    assert control.get("r1").tally == NO_INPUT

    tally = control.record_input("r1", "mac", batch.events)
    assert tally == InputTally(1, 0, True, frozenset({"left"}))
    assert SECRET not in repr(control.get("r1"))

    with caplog.at_level(logging.INFO, logger="maxd.live.handoff"):
        state = control.hand_back("r1", "mac")
    assert holder(state) is Holder.AGENT and not state.finish_step
    assert SECRET not in caplog.text
    # The run continues from the page as left: an act on the pre-hold
    # view is refused until the agent looks again.
    assert stale_view_refusal(state, Surface.BROWSER) is not None
    # The next hold starts a fresh tally.
    control.take_over("r1", "phone")
    assert control.get("r1").tally == NO_INPUT


def test_hub_dispatches_on_the_held_runs_page_and_releases() -> None:
    async def run() -> None:
        cdp = FakeCdp()
        hub, session = _hub(cdp)
        batch = _batch(
            {"kind": "down", "x": 0.5, "y": 0.5, "button": "left", "clicks": 1},
            {"kind": "text", "text": SECRET},
        )
        await hub.send_input("r1", batch.events, NO_INPUT)
        # Fractions of the picture become CSS pixels of the 800x600 page.
        assert session.opened_for == ["r1"]
        assert cdp.commands[0] == ("Page.getLayoutMetrics", {})
        assert cdp.commands[1][1]["x"] == 400.0 and cdp.commands[1][1]["y"] == 300.0
        assert cdp.commands[2] == ("Input.insertText", {"text": SECRET})
        # The session is kept across batches and dropped at release,
        # which lets go of the button the press left down.
        await hub.send_input("r1", batch.events, NO_INPUT)
        assert session.opened_for == ["r1"]
        await hub.release_input("r1", frozenset({"left"}))
        assert cdp.commands[-1][1]["type"] == "mouseReleased"
        assert cdp.detached

    asyncio.run(run())


def test_hub_input_failure_drops_the_session_and_logs_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def run() -> None:
        cdp = FakeCdp()
        hub, session = _hub(cdp)
        batch = _batch({"kind": "text", "text": SECRET})
        cdp.dead = True
        with (
            caplog.at_level(logging.WARNING, logger="maxd.live.browser_input"),
            pytest.raises(InputUnavailable),
        ):
            await hub.send_input("r1", batch.events, NO_INPUT)
        assert SECRET not in caplog.text
        # The dead session was dropped: the next batch opens a fresh one.
        cdp.dead = False
        await hub.send_input("r1", batch.events, NO_INPUT)
        assert session.opened_for == ["r1", "r1"]

    asyncio.run(run())


def test_take_over_if_live_refuses_unknown_runs_and_forgets_dead_ones() -> None:
    control = OwnerControl()
    # Unknown run: refused, answered as the agent, nothing stored.
    state = control.take_over_if_live("no-such-run", "phone", False, lambda run_id: False)
    assert state == AGENT_CONTROL and holder(state) is Holder.AGENT
    assert "no-such-run" not in control
    # A dead run's leftover entry is forgotten by the refusal, not kept.
    control.take_over("r1", "mac")
    control.hand_back("r1", "mac")
    assert "r1" in control  # the release stamp a live run still needs
    state = control.take_over_if_live("r1", "phone", False, lambda run_id: False)
    assert state == AGENT_CONTROL and "r1" not in control
    # A live run is taken over as before.
    state = control.take_over_if_live("r2", "phone", True, lambda run_id: True)
    assert holder(state) is Holder.OWNER and state.finish_step and "r2" in control
    # A run that ends while the take is in flight strands no entry.
    answers = iter((True, False))
    state = control.take_over_if_live("r3", "phone", False, lambda run_id: next(answers))
    assert state == AGENT_CONTROL and "r3" not in control
