"""Unit tests: the real-pointer and pid paths (task 609).

The owner's real pointer and keyboard are taken only while the owner
is away, with the target in front and key focus verified per chunk;
otherwise events go to the pid as before.
"""

from pathlib import Path

import pytest
from test_background_harness import PathsDesk, PresenceStub

from maxd.desktop.cua import NoDriver
from maxd.desktop.input import Step
from maxd.desktop.presence import OwnerPresence
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode, Frame

_TEXT = AxNode("AXTextArea", 42, frame=Frame(0, 0, 100, 50))


def _away_desk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, node: AxNode | None = None
) -> PathsDesk:
    return PathsDesk(
        monkeypatch, tmp_path, cua_state=NoDriver("cua-driver is not installed"),
        away=True, node=node,
    )  # fmt: skip


def test_real_pointer_only_while_owner_away_and_pointer_put_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _away_desk(monkeypatch, tmp_path)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: real")
    assert "not installed" in note
    assert desk.editor.activated == 1  # brought forward for the real click
    assert len(desk.events.hid_posts) == 2
    assert desk.events.pid_posts == []
    assert desk.events.warps == [(10.0, 20.0)]
    assert desk.presence.notes == [(100.0, 100.0)]
    assert desk.driver.restore_focus() == "test.other"


def test_owner_present_without_cua_uses_pid_and_activates_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = PathsDesk(
        monkeypatch, tmp_path, cua_state=NoDriver("cua-driver is not installed"), away=False
    )
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "owner present" in note
    assert [pid for pid, _ in desk.events.pid_posts] == [7, 7]
    assert desk.events.hid_posts == []
    assert desk.editor.activated == 0


def test_owner_returning_mid_batch_lets_go_of_the_real_pointer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=NoDriver("no driver"), away=True)
    first = desk.act(Step(action="click", ref="a1"))
    desk.presence.away_now = False
    second = desk.act(Step(action="click", ref="a1"))
    assert first is not None and first.startswith("Path: real")
    assert second is not None and second.startswith("Path: pid")
    assert len(desk.events.hid_posts) == 2
    assert len(desk.events.pid_posts) == 2


class _ReturningPresence(PresenceStub):
    """Away at the step boundary, back by the time the target is front."""

    def __init__(self) -> None:
        super().__init__(True)
        self.reads = 0

    def away(self) -> bool:
        self.reads += 1
        return self.reads == 1


def test_owner_returning_while_target_comes_forward_keeps_pointer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _away_desk(monkeypatch, tmp_path)
    desk.driver.paths.presence = _ReturningPresence()
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "owner returned" in note
    assert desk.events.hid_posts == []
    assert len(desk.events.pid_posts) == 2


def test_pid_fallback_after_fronting_uses_the_brought_context(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 17: _real fronted the target, then the pid fallback
    re-fronted it from the stale context (Max still recorded as front)."""
    desk = PathsDesk(
        monkeypatch, tmp_path, front="dev.senoldogan.max",
        cua_state=NoDriver("no driver"), away=True,
    )  # fmt: skip
    desk.driver.paths.presence = _ReturningPresence()
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert desk.editor.activated == 1
    assert desk.events.hid_posts == []
    assert len(desk.events.pid_posts) == 2


def test_real_typing_stops_when_front_app_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = _away_desk(monkeypatch, tmp_path, node=_TEXT)
    original_post = desk.events.CGEventPost

    def post_and_switch(tap: int, event: object) -> None:
        original_post(tap, event)
        if len(desk.events.hid_posts) == 2:  # first chunk is in; owner switches app
            desk.mac.switch_front(desk.other)

    monkeypatch.setattr(desk.events, "CGEventPost", post_and_switch)
    with pytest.raises(DesktopError, match="front app changed while typing"):
        desk.act(Step(action="type", ref="a1", text="x" * 60))
    assert len(desk.events.hid_posts) == 2


def test_real_typing_stops_when_a_panel_takes_key_focus(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 3: Spotlight/SecurityAgent take key focus without
    changing the layer-0 front pid; the rest must not land in the panel."""
    desk = _away_desk(monkeypatch, tmp_path, node=_TEXT)
    original_post = desk.events.CGEventPost

    def post_and_panel(tap: int, event: object) -> None:
        original_post(tap, event)
        if len(desk.events.hid_posts) == 2:
            desk.ax.focused_app_pid = 999  # the panel, front pid unchanged

    monkeypatch.setattr(desk.events, "CGEventPost", post_and_panel)
    with pytest.raises(DesktopError, match="front app changed"):
        desk.act(Step(action="type", ref="a1", text="x" * 60))
    assert len(desk.events.hid_posts) == 2


def test_real_typing_stops_when_focused_element_changes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 3: system-wide focused element must stay the field."""
    desk = _away_desk(monkeypatch, tmp_path, node=_TEXT)
    original_post = desk.events.CGEventPost

    def post_and_refocus(tap: int, event: object) -> None:
        original_post(tap, event)
        if len(desk.events.hid_posts) == 2:
            desk.ax.focused_element = object()

    monkeypatch.setattr(desk.events, "CGEventPost", post_and_refocus)
    with pytest.raises(DesktopError, match="front app changed"):
        desk.act(Step(action="type", ref="a1", text="x" * 60))
    assert len(desk.events.hid_posts) == 2


def test_real_chord_checks_key_focus_before_sending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 3: the chord real path had no front check at all."""
    desk = _away_desk(monkeypatch, tmp_path)
    desk.ax.focused_app_pid = 999  # a panel holds key focus over the target
    with pytest.raises(DesktopError, match="front app changed"):
        desk.act(Step(action="key_combo", key="cmd+s"))
    assert desk.events.hid_posts == []


def test_unreadable_pointer_location_uses_pid_not_real(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 15: no pointer location, no HID, nothing to warp back."""
    desk = _away_desk(monkeypatch, tmp_path)

    def no_location(source: None) -> None:
        return None

    monkeypatch.setattr(desk.events, "CGEventCreate", no_location)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "pointer" in note
    assert desk.events.hid_posts == []
    assert len(desk.events.pid_posts) == 2
    assert desk.editor.activated == 0  # never fronted for a real step


def test_real_scroll_warps_to_the_point_first(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 16: a HID scroll lands under the cursor."""
    desk = _away_desk(monkeypatch, tmp_path)
    note = desk.act(Step(action="scroll", ref="a1", delta=-200))
    assert note is not None and note.startswith("Path: real")
    assert len(desk.events.hid_posts) == 1
    assert desk.events.warps == [(125.0, 110.0), (10.0, 20.0)]


def _stop_after_first_chunk(desk: PathsDesk, monkeypatch: pytest.MonkeyPatch) -> None:
    stopped = [False]
    desk.live = lambda: not stopped[0]
    original_hid, original_pid = desk.events.CGEventPost, desk.events.CGEventPostToPid

    def hid(tap: int, event: object) -> None:
        original_hid(tap, event)
        if len(desk.events.hid_posts) == 2:
            stopped[0] = True

    def pid(pid_: int, event: object) -> None:
        original_pid(pid_, event)
        if len(desk.events.pid_posts) == 2:
            stopped[0] = True

    monkeypatch.setattr(desk.events, "CGEventPost", hid)
    monkeypatch.setattr(desk.events, "CGEventPostToPid", pid)


def test_stop_stops_real_typing_between_chunks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 13: a stop must stop real-keyboard typing."""
    desk = _away_desk(monkeypatch, tmp_path, node=_TEXT)
    _stop_after_first_chunk(desk, monkeypatch)
    with pytest.raises(DesktopError, match="run has ended"):
        desk.act(Step(action="type", ref="a1", text="x" * 60))
    assert len(desk.events.hid_posts) == 2


def test_stop_stops_pid_typing_between_chunks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 13: a stop must stop pid typing too."""
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=NoDriver("no driver"), away=False, node=_TEXT)
    _stop_after_first_chunk(desk, monkeypatch)
    with pytest.raises(DesktopError, match="run has ended"):
        desk.act(Step(action="type", ref="a1", text="x" * 60))
    assert len(desk.events.pid_posts) == 2


def test_owner_input_between_steps_ends_the_real_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test gap: real OwnerPresence with the real path, not a boolean stub.

    The owner touches the mouse just after our step's span; the next
    step must not take the real pointer (review finding 1's probe,
    through dispatch)."""
    desk = _away_desk(monkeypatch, tmp_path)
    now, idle = [1000.0], [900.0]
    desk.driver.paths.clock = lambda: now[0]
    desk.driver.paths.presence = OwnerPresence(lambda: idle[0], lambda: now[0], 60)
    first = desk.act(Step(action="click", ref="a1"))
    assert first is not None and first.startswith("Path: real")
    # Owner input 0.4 s after our span ended; next step a second later.
    now[0], idle[0] = 1001.0, 0.6
    second = desk.act(Step(action="click", ref="a1"))
    assert second is not None and second.startswith("Path: pid")
    assert len(desk.events.hid_posts) == 2
    assert len(desk.events.pid_posts) == 2


def test_owner_mouse_input_between_button_events_releases_only_max_button(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 696: returning during a borrowed click aborts rather than falling back."""
    desk = _away_desk(monkeypatch, tmp_path)
    post = desk.events.CGEventPost

    def owner_moves_after_press(tap: int, event: object) -> None:
        post(tap, event)
        if len(desk.events.hid_posts) == 1:
            desk.borrow.stop(True)
            desk.events.location = (31.0, 29.0)

    monkeypatch.setattr(desk.events, "CGEventPost", owner_moves_after_press)
    with pytest.raises(DesktopError, match=r"You returned.*Look again"):
        desk.act(Step(action="click", ref="a1"))
    assert [event[1] for event in desk.events.hid_posts if isinstance(event, tuple)] == [1, 2]
    assert desk.events.pid_posts == []
    assert desk.events.warps == []
    assert not desk.presence.away()
    assert desk.driver.restore_focus() is None


def test_owner_key_during_borrow_stops_before_next_text_chunk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 696: cleanup is one key-up, not a second typed chunk."""
    desk = _away_desk(monkeypatch, tmp_path, _TEXT)
    post = desk.events.CGEventPost

    def owner_types(tap: int, event: object) -> None:
        post(tap, event)
        desk.borrow.stop(True)

    monkeypatch.setattr(desk.events, "CGEventPost", owner_types)
    with pytest.raises(DesktopError, match=r"You returned.*Look again"):
        desk.act(Step(action="type", ref="a1", text="x" * 50))
    assert desk.events.hid_posts == [("key", 0, True), ("key", 0, False)]
    assert desk.events.pid_posts == [] and desk.events.warps == []
