"""Self-control hard deny right before native input (task 156)."""

import pytest

from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.view import AxNode


class _App:
    def __init__(self, bundle: str) -> None:
        self.bundle = bundle

    def bundleIdentifier(self) -> str:
        return self.bundle

    def localizedName(self) -> str:
        return self.bundle

    def processIdentifier(self) -> int:
        return 7

    def activateWithOptions_(self, options: int) -> bool:
        return True


class _Workspace:
    def runningApplications(self) -> list[_App]:
        return [_App("test.editor")]


class _WorkspaceClass:
    def sharedWorkspace(self) -> _Workspace:
        return _Workspace()


class _Frontmost:
    """The live front app, as FrontmostApp.frontmost_app reports it."""

    def __init__(self, front: str) -> None:
        self.front = _App(front)

    def frontmost_app(self) -> _App:
        return self.front


def test_self_control_is_denied_right_before_native_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    frontmost = _Frontmost("dev.senoldogan.max")
    driver = MacDriver()
    monkeypatch.setattr(
        driver, "_interfaces", lambda: (None, None, None, _WorkspaceClass(), frontmost)
    )
    with pytest.raises(DesktopError, match="cannot control itself"):
        driver.focus("test.editor")
    with pytest.raises(DesktopError, match="cannot control itself"):
        driver.focus("dev.senoldogan.max.agent")
    snapshot = Snapshot("test.editor", 7, AxNode("AXButton", 42, title="Send"), False)

    with pytest.raises(DesktopError, match="cannot control itself"):
        driver.prepare(snapshot, 42, Step(action="click", ref="a1"))

    # Approved while another app was frontmost, Max came forward before
    # the native input: perform re-checks and never clicks.
    frontmost.front = _App("test.editor")
    node = AxNode("AXButton", 42, title="Send")
    monkeypatch.setattr(driver, "_pid", 7)
    monkeypatch.setattr(driver, "_elements", {42: (object(), node)})

    def guard(ax: object, root: object, element: object, expected: AxNode) -> AxNode:
        return node

    def app_element(ax: object, pid: int) -> object:
        return object()

    clicked: list[str] = []

    def click(*args: object) -> None:
        clicked.append("click")

    monkeypatch.setattr(driver, "_guard", guard)
    monkeypatch.setattr("maxd.desktop.mac.app_element", app_element)
    monkeypatch.setattr("maxd.desktop.mac.click", click)
    prepared = driver.prepare(snapshot, 42, Step(action="click", ref="a1"))
    frontmost.front = _App("dev.senoldogan.max.agent")
    with pytest.raises(DesktopError, match="cannot control itself"):
        prepared.act()
    assert clicked == []
