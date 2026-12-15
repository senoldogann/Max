"""Unit tests: cua / ax dispatch choice with fakes (task 609).

A background step through cua-driver takes neither the owner's pointer
nor focus; guards run before any dispatch. Real-pointer and pid paths
are in test_background_real.py, cua typing in test_background_cua_type.py.
"""

from pathlib import Path

import pytest
from test_background_harness import CuaStub, PathsDesk

from maxd.desktop.cua import NoDriver
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopError, DesktopRefusal


def test_cua_click_takes_no_focus_even_while_max_is_front(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, front="dev.senoldogan.max", cua_state=cua, away=False)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: cua")
    assert [tool for tool, _ in cua.calls] == ["get_window_state", "click"]
    assert cua.calls[1][1]["x"] == 125 and cua.calls[1][1]["y"] == 110
    assert desk.editor.activated == 0
    assert desk.events.pid_posts == [] and desk.events.hid_posts == []
    assert desk.driver.restore_focus() is None


def test_ax_press_success_notes_ax_and_never_reaches_cua(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, press=0)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: ax")
    assert cua.calls == []
    assert desk.editor.activated == 0


def test_refused_app_is_refused_before_any_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=True, bundle="com.apple.Passwords")
    with pytest.raises(DesktopRefusal):
        desk.act(Step(action="click", ref="a1"))
    assert cua.calls == []
    assert desk.events.hid_posts == [] and desk.events.pid_posts == []


def test_driver_refused_falls_back_and_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub(refuse={"click": "same_pid_keyboard_ambiguity"})
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "cua-driver refused: same_pid_keyboard_ambiguity" in note
    assert len(desk.events.pid_posts) == 2

    cua = CuaStub(refuse={"click": "ambiguous"})
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=True)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: real")
    assert "cua-driver refused: ambiguous" in note
    assert len(desk.events.hid_posts) == 2


def test_cua_scroll_and_key_combo_and_inexpressible_key(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua)
    note = desk.act(Step(action="scroll", ref="a1", delta=-200))
    assert note is not None and note.startswith("Path: cua")
    scroll = cua.calls[-1][1]
    assert scroll["direction"] == "down" and scroll["amount"] == 10

    note = desk.act(Step(action="key_combo", key="cmd+s"))
    assert note is not None and note.startswith("Path: cua")
    assert cua.calls[-1][0] == "press_key"
    assert cua.calls[-1][1]["key"] == "s"
    assert cua.calls[-1][1]["modifiers"] == ["cmd"]

    calls_before = len(cua.calls)
    note = desk.act(Step(action="key_combo", key="cmd+="))
    assert note is not None and note.startswith("Path: pid")
    assert "not named by cua-driver" in note
    assert len(cua.calls) == calls_before
    assert len(desk.events.pid_posts) == 2


def test_no_on_screen_window_falls_back_without_sending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    desk.mac.window_frames[7] = None
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "cua-driver refused: no_on_screen_window" in note
    assert cua.calls == []
    assert len(desk.events.pid_posts) == 2


def test_cua_click_in_another_window_falls_back_without_sending(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 7: the app's first layer-0 window is not the
    control's window, so a background click would land in the wrong one."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    desk.mac.window_frames[7] = (1007, (500.0, 0.0, 800.0, 600.0))
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "cua-driver refused: window_mismatch" in note
    assert cua.calls == []
    assert len(desk.events.pid_posts) == 2


def test_cua_click_with_unreadable_control_window_falls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 7: no AXWindow frame to match is a mismatch, not a guess."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=False)
    desk.ax.window_frame = None
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")
    assert "window_mismatch" in note
    assert cua.calls == []


def test_inexpressible_key_uses_real_pointer_while_owner_away(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, away=True)
    note = desk.act(Step(action="key_combo", key="cmd+="))
    assert note is not None and note.startswith("Path: real")
    assert "not named by cua-driver" in note
    assert cua.calls == []
    assert len(desk.events.hid_posts) == 2
    assert desk.events.pid_posts == []


def test_no_driver_still_dispatches_by_presence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=NoDriver("no driver"), away=False)
    note = desk.act(Step(action="click", ref="a1"))
    assert note is not None and note.startswith("Path: pid")


def test_stop_during_driver_resolution_sends_no_cua_click(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Attacker review finding 13: a stop landing while the driver
    resolves was ignored on the cua path; only _send_events rechecked."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, away=False)
    stopped = [False]
    desk.live = lambda: not stopped[0]

    def resolver() -> CuaStub:
        stopped[0] = True  # the stop lands during resolution
        return cua

    desk.driver.paths.resolver = resolver
    with pytest.raises(DesktopError, match="run has ended"):
        desk.act(Step(action="click", ref="a1"))
    assert cua.calls == []
    assert desk.events.pid_posts == [] and desk.events.hid_posts == []


def test_stop_during_driver_resolution_sends_no_ax_press(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Attacker review finding 13: with Max in front the AX path resolves
    the driver first, and a stop landing there still sent AXPress."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, front="dev.senoldogan.max", press=0)
    stopped = [False]
    desk.live = lambda: not stopped[0]
    presses: list[str] = []

    def record(element: object, action: str) -> int:
        presses.append(action)
        return 0

    monkeypatch.setattr(desk.ax, "AXUIElementPerformAction", record)

    def resolver() -> CuaStub:
        stopped[0] = True  # the stop lands during resolution
        return cua

    desk.driver.paths.resolver = resolver
    with pytest.raises(DesktopError, match="run has ended"):
        desk.act(Step(action="click", ref="a1"))
    assert presses == []
    assert cua.calls == []
    assert desk.events.pid_posts == [] and desk.events.hid_posts == []
