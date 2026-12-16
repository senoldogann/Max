"""Task 606: native model capture stays within a positively matched window."""

from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from PIL import Image

from maxd.desktop.ax import AX
from maxd.desktop.errors import DesktopError
from maxd.desktop.sight_native import capture_checked, check_focus, select_window
from maxd.desktop.types import Snapshot
from maxd.desktop.view.nodes import AxNode, Frame

_AREA = Frame(20, 40, 100, 80)
_SNAPSHOT = Snapshot("fixture.app", 7, AxNode("AXWindow", 42, title="Example", frame=_AREA), False)


def _window(
    window_id: int, *, pid: int = 7, title: str = "Example", visible: bool = True
) -> object:
    return SimpleNamespace(
        windowID=lambda: window_id,
        owningApplication=lambda: SimpleNamespace(
            processID=lambda: pid, bundleIdentifier=lambda: "fixture.app"
        ),
        frame=lambda: SimpleNamespace(
            origin=SimpleNamespace(x=20, y=40), size=SimpleNamespace(width=100, height=80)
        ),
        title=lambda: title,
        isOnScreen=lambda: visible,
    )


def test_unique_window_matches_identity_and_title() -> None:
    target = _window(1)
    assert (
        select_window([_window(2, pid=8), _window(3, title="Other"), target], _SNAPSHOT) is target
    )


@pytest.mark.parametrize(
    "candidates", [[], [_window(1, visible=False)], [_window(1), _window(2, visible=False)]]
)
def test_missing_hidden_or_ambiguous_window_is_not_replaced(candidates: list[object]) -> None:
    with pytest.raises(DesktopError, match="could not be matched"):
        select_window(candidates, _SNAPSHOT)


def test_driver_key_is_checked_before_reading_any_fresh_window_contents(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ax = cast(AX, object())
    fake_window = object()

    def element(*_: object) -> object:
        return object()

    def focused(*_: object) -> object:
        return fake_window

    def unexpected_read(*_: object) -> None:
        pytest.fail("unmatched AX target must not be read")

    monkeypatch.setattr("maxd.desktop.sight_native.app_element", element)
    monkeypatch.setattr("maxd.desktop.sight_native.attribute", focused)
    monkeypatch.setattr("maxd.desktop.sight_native.read_tree", unexpected_read)
    with pytest.raises(DesktopError, match="could not be matched"):
        check_focus(ax, _SNAPSHOT, lambda _: 43, tmp_path)


def test_window_identity_is_confirmed_again_before_pixels_are_returned() -> None:
    order: list[str] = []

    def focus() -> None:
        order.append("focus")

    def capture() -> Image.Image:
        order.append("capture")
        return Image.new("RGB", (100, 80), "white")

    target = _window(1)
    replacement = _window(2)
    windows = iter([(target,), (replacement,)])
    with pytest.raises(DesktopError, match="could not be matched"):
        capture_checked(_SNAPSHOT, focus, lambda: next(windows), lambda _: capture(), None)
    assert order == ["focus", "focus", "capture", "focus"]


def test_pixels_can_return_for_one_unchanged_window() -> None:
    target = _window(1)
    picture = capture_checked(
        _SNAPSHOT,
        lambda: None,
        lambda: (target,),
        lambda _: Image.new("RGB", (100, 80), "white"),
        None,
    )
    assert picture.frame == _AREA
    assert picture.jpeg.startswith(b"\xff\xd8")
    assert not picture.ocr_available


def test_an_unknown_still_error_is_not_a_permission_diagnosis() -> None:
    """Task 917: only a negative preflight is evidence for changing Max's grants."""
    from maxd.desktop.sight_native import _response  # pyright: ignore[reportPrivateUsage]

    with pytest.raises(DesktopError) as caught:
        _response(lambda finish: finish(None, RuntimeError("private window name")))
    assert str(caught.value) == "The Mac could not return a screenshot."
