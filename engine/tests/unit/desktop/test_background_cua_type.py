"""Unit tests: typing through cua-driver (task 609)."""

from pathlib import Path

import pytest
from test_background_harness import CuaStub, PathsDesk

from maxd.desktop.cua import Arguments, CuaResult
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopError
from maxd.desktop.view import AxNode, Frame

_TEXT = AxNode("AXTextArea", 42, frame=Frame(0, 0, 100, 50))


def test_cua_type_chunks_and_partial_refusal_never_falls_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, node=_TEXT)
    note = desk.act(Step(action="type", ref="a1", text="x" * 250))
    assert note is not None and note.startswith("Path: cua")
    assert [len(str(args["text"])) for _, args in cua.calls] == [100, 100, 50]

    cua = CuaStub(refuse={"type_text": "ambiguous"}, refuse_after=1)
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, node=_TEXT, away=True)
    with pytest.raises(DesktopError, match="typed 100 of 150"):
        desk.act(Step(action="type", ref="a1", text="y" * 150))
    assert desk.events.hid_posts == [] and desk.events.pid_posts == []


@pytest.mark.parametrize("text", ["line one\nline two", "a\tb"])
def test_cua_type_refuses_newlines_and_tabs_like_other_paths(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, text: str
) -> None:
    """Review finding 6: _cua_type sent what the event paths refuse."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, node=_TEXT)
    with pytest.raises(DesktopError, match="multiline or tabbed"):
        desk.act(Step(action="type", ref="a1", text=text))
    assert cua.calls == []
    assert desk.events.hid_posts == [] and desk.events.pid_posts == []


def test_cua_type_rechecks_focus_before_each_chunk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Review finding 6: focus was checked once, before chunk one only."""
    cua = CuaStub()
    desk = PathsDesk(monkeypatch, tmp_path, cua_state=cua, node=_TEXT)
    original_call = cua.call

    def call_and_refocus(tool: str, arguments: Arguments) -> CuaResult:
        result = original_call(tool, arguments)
        if tool == "type_text":
            desk.ax.focused_element = object()  # owner clicked elsewhere
        return result

    monkeypatch.setattr(cua, "call", call_and_refocus)
    with pytest.raises(DesktopError, match="Click or focus"):
        desk.act(Step(action="type", ref="a1", text="x" * 150))
    assert [tool for tool, _ in cua.calls] == ["type_text"]
