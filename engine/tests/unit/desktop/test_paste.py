"""Task 631: paste works only through selected text on the focused Mac field."""

from pathlib import Path
from unittest.mock import Mock, sentinel

import pytest
from test_background_harness import CuaStub, PathsDesk

from maxd.desktop.background import AX_NOTE
from maxd.desktop.input import Step
from maxd.desktop.native_input import paste_text
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode


@pytest.mark.parametrize("text", ["hello", "one\ntwo"])
@pytest.mark.parametrize("status", [0, -25205, -25208, -25204])
def test_paste_never_sends_keystrokes(text: str, status: int) -> None:
    ax = Mock()
    ax.AXUIElementCopyAttributeValue.return_value = (0, sentinel.field)
    ax.AXUIElementSetAttributeValue.return_value = status
    args = (ax, sentinel.root, sentinel.field, AxNode("AXTextArea", 1), text)
    if status:
        with pytest.raises(DesktopError, match="paste"):
            paste_text(*args)
    else:
        paste_text(*args)
    ax.AXUIElementSetAttributeValue.assert_called_once_with(sentinel.field, "AXSelectedText", text)


@pytest.mark.parametrize(("focus", "role"), [(False, "AXTextArea"), (True, "AXSecureTextField")])
def test_paste_does_not_touch_the_wrong_field(focus: bool, role: str) -> None:
    ax = Mock()
    ax.AXUIElementCopyAttributeValue.return_value = (0, sentinel.field if focus else sentinel.other)
    with pytest.raises(DesktopError, match="focus"):
        paste_text(ax, sentinel.root, sentinel.field, AxNode(role, 1), "fixture")
    ax.AXUIElementSetAttributeValue.assert_not_called()


def _field_desk(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    typing: int,
    cua_state: CuaStub | None = None,
    away: bool = False,
) -> PathsDesk:
    desk = PathsDesk(
        monkeypatch,
        tmp_path,
        cua_state=cua_state,
        away=away,
        node=AxNode("AXTextField", 42),
        typing=typing,
    )
    # The looked-at window is the focused one, so the window check passes.
    monkeypatch.setattr(desk.driver, "_keys", {desk.ax.window: 42})

    def guard(*_: object) -> AxNode:
        return desk.node

    monkeypatch.setattr("maxd.desktop.control_steps.guard_control", guard)
    return desk


@pytest.mark.parametrize("away", [False, True])
def test_a_refused_paste_never_takes_the_key_event_or_driver_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, away: bool
) -> None:
    """Found merging main's background input paths (#564) into PR #517:
    ``paste`` fell through to ``InputPaths.dispatch``, which sends a field
    that refuses AXSelectedText key events or cua-driver typing. A paste
    the field refuses must send nothing at all."""
    cua = CuaStub()
    desk = _field_desk(monkeypatch, tmp_path, -25208, cua_state=cua, away=away)
    with pytest.raises(DesktopError, match="paste"):
        desk.act(Step(action="paste", ref="a42", text="fixture"))
    assert not desk.events.pid_posts and not desk.events.hid_posts
    assert [tool for tool, _ in cua.calls if tool != "get_window_state"] == []


def test_a_paste_whose_field_lost_focus_is_refused_before_the_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 631: the focus is checked right before the write, through the driver."""
    desk = _field_desk(monkeypatch, tmp_path, 0)
    desk.ax.focused_element = object()
    writes: list[str] = []
    original = desk.ax.AXUIElementSetAttributeValue

    def record(element: object, attribute: str, value: str | bool) -> int:
        writes.append(attribute)
        return original(element, attribute, value)

    monkeypatch.setattr(desk.ax, "AXUIElementSetAttributeValue", record)
    with pytest.raises(DesktopError, match="focus"):
        desk.act(Step(action="paste", ref="a42", text="fixture"))
    assert "AXSelectedText" not in writes


def test_a_paste_into_the_focused_field_goes_through_selected_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Task 631: the accepted paste is one AX write and no event."""
    desk = _field_desk(monkeypatch, tmp_path, 0, cua_state=CuaStub(), away=True)
    assert desk.act(Step(action="paste", ref="a42", text="fixture")) == AX_NOTE
    assert not desk.events.pid_posts and not desk.events.hid_posts
