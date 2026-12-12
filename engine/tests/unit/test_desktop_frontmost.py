"""Live frontmost-app reading from the window list (task 164).

NSWorkspace.frontmostApplication() freezes in maxd, so the driver reads
the first on-screen layer-0 window's owner through FrontmostApp instead.
"""

from pathlib import Path

import pytest

from maxd.desktop.input import Step
from maxd.desktop.mac import FrontmostApp, MacDriver, frontmost_pid
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.view import AxNode

_LAYER = "kCGWindowLayer"
_PID = "kCGWindowOwnerPID"


class _App:
    def __init__(self, bundle: str, pid: int = 7) -> None:
        self.bundle = bundle
        self.pid = pid
        self.activated = False
        #: The window server an activation shows up in, if any.
        self.screen: _Frontmost | None = None

    def bundleIdentifier(self) -> str:
        return self.bundle

    def localizedName(self) -> str:
        return self.bundle

    def processIdentifier(self) -> int:
        return self.pid

    def activateWithOptions_(self, options: int) -> bool:
        self.activated = True
        if self.screen is not None:
            self.screen.front = self
        return True


class _Windows:
    kCGWindowListOptionOnScreenOnly = 1
    kCGWindowListExcludeDesktopElements = 16
    kCGWindowLayer = _LAYER
    kCGWindowOwnerPID = _PID

    def __init__(self, windows: list[dict[str, object]] | None) -> None:
        self.windows = windows
        self.options: int | None = None

    def CGWindowListCopyWindowInfo(
        self, option: int, relative_to_window: int
    ) -> list[dict[str, object]] | None:
        self.options = option
        assert relative_to_window == 0
        return self.windows


class _Apps:
    def __init__(self, by_pid: dict[int, _App]) -> None:
        self.by_pid = by_pid

    def runningApplicationWithProcessIdentifier_(self, pid: int) -> _App | None:
        return self.by_pid.get(pid)


def test_frontmost_pid_takes_the_first_layer_zero_window() -> None:
    windows: list[dict[str, object]] = [
        {_LAYER: 24, _PID: 90},  # menu bar
        {_LAYER: 0, _PID: 42},  # front app's window
        {_LAYER: 0, _PID: 43},  # behind it
    ]
    assert frontmost_pid(windows, _LAYER, _PID) == 42
    assert frontmost_pid([{_LAYER: 20, _PID: 90}], _LAYER, _PID) is None
    assert frontmost_pid([], _LAYER, _PID) is None
    assert frontmost_pid([{_LAYER: 0}], _LAYER, _PID) is None
    assert frontmost_pid([{_LAYER: 0, _PID: 0}], _LAYER, _PID) is None
    assert frontmost_pid([{_LAYER: 0, _PID: "42"}], _LAYER, _PID) is None
    assert frontmost_pid([{_LAYER: 0, _PID: True}], _LAYER, _PID) is None


class _BridgedInt(int):
    """Stands in for PyObjC's OC_PythonLong, an int subclass."""


def test_frontmost_pid_accepts_bridged_numbers() -> None:
    windows = [{_LAYER: _BridgedInt(0), _PID: _BridgedInt(42)}]
    pid = frontmost_pid(windows, _LAYER, _PID)
    assert pid == 42
    assert type(pid) is int


def test_frontmost_app_reads_the_window_list_live() -> None:
    editor = _App("test.editor", pid=42)
    windows = _Windows([{_LAYER: 24, _PID: 90}, {_LAYER: 0, _PID: 42}])
    frontmost = FrontmostApp(windows, _Apps({42: editor}))
    assert frontmost.frontmost_app() is editor
    assert windows.options == 1 | 16

    # The next call sees the switch: nothing is cached in the adapter.
    moved: list[dict[str, object]] = [{_LAYER: 0, _PID: 43}]
    windows.windows = moved
    assert frontmost.frontmost_app() is None  # owner already gone
    windows.windows = []
    assert frontmost.frontmost_app() is None
    windows.windows = None
    assert frontmost.frontmost_app() is None


class _Workspace:
    def __init__(self, apps: list[_App]) -> None:
        self.apps = apps

    def runningApplications(self) -> list[_App]:
        return self.apps


class _WorkspaceClass:
    def __init__(self) -> None:
        self.apps: list[_App] = []
        self.reads = 0

    def sharedWorkspace(self) -> _Workspace:
        self.reads += 1
        return _Workspace(self.apps)


class _Frontmost:
    def __init__(self, front: _App | None) -> None:
        self.front = front

    def frontmost_app(self) -> _App | None:
        return self.front


class _NoWindowAX:
    """Fake AX: the target has no focused window (task 226)."""

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, options: object
    ) -> tuple[int, None]:
        return -25212, None  # kAXErrorNoValue


def _driver(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    workspace: _WorkspaceClass,
    frontmost: _Frontmost,
) -> MacDriver:
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(
        driver, "_interfaces", lambda: (_NoWindowAX(), None, None, workspace, frontmost)
    )
    return driver


def test_identify_and_focus_use_the_live_front_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    workspace = _WorkspaceClass()
    frontmost = _Frontmost(_App("test.editor"))
    driver = _driver(monkeypatch, tmp_path, workspace, frontmost)
    assert driver.identify(None) == "test.editor"

    # Focusing by bundle id re-reads the running list on every call, so
    # an app launched after the first read is found on the next one.
    with pytest.raises(DesktopError, match="Choose one running Mac app"):
        driver.focus("test.later")
    later = _App("test.later", pid=8)
    later.screen = frontmost
    workspace.apps = [later]
    driver.focus("test.later")
    assert later.activated
    assert workspace.reads == 2


def test_no_front_app_fails_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    workspace = _WorkspaceClass()
    workspace.apps = [_App("test.editor")]
    driver = _driver(monkeypatch, tmp_path, workspace, _Frontmost(None))
    with pytest.raises(DesktopError, match="no front Mac app"):
        driver.identify(None)
    with pytest.raises(DesktopError, match="no front Mac app"):
        driver.focus("test.editor")
    snapshot = Snapshot("test.editor", 7, AxNode("AXButton", 42, title="Send"), False)
    with pytest.raises(DesktopError, match="no front Mac app"):
        driver.prepare(snapshot, 42, Step(action="click", ref="a1"))


def test_prepare_rejects_a_target_app_that_moved_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Snapshot was TextEdit and TextEdit is gone; the target moved. A target
    # that merely sits behind another app is fine (task 138).
    frontmost = _Frontmost(_App("test.other", pid=9))
    workspace = _WorkspaceClass()
    driver = _driver(monkeypatch, tmp_path, workspace, frontmost)
    monkeypatch.setattr(driver, "_pid", 7)
    snapshot = Snapshot("test.editor", 7, AxNode("AXButton", 42, title="Send"), False)
    with pytest.raises(DesktopError, match="changed while waiting"):
        driver.prepare(snapshot, 42, Step(action="click", ref="a1"))
