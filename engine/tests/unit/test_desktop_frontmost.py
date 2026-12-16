"""Live frontmost-app reading from the window list (task 164).

NSWorkspace.frontmostApplication() freezes in maxd, so the driver reads
the first on-screen layer-0 window's owner through FrontmostApp instead.
"""

from pathlib import Path

import pytest

from maxd.desktop.apps import AppInfo
from maxd.desktop.front import FrontmostApp, frontmost_pid
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import DesktopError, Snapshot
from maxd.desktop.view import AxNode
from support.fake_mac import FakeApp, FakeMac, NoWindowAX

_LAYER = "kCGWindowLayer"
_PID = "kCGWindowOwnerPID"


class _Url:
    def __init__(self, path: str) -> None:
        self._path = path

    def path(self) -> str:
        return self._path


class _App:
    """An NSRunningApplication, as the window list's pid resolves to."""

    def __init__(self, bundle: str, pid: int) -> None:
        self.bundle = bundle
        self.pid = pid

    def bundleIdentifier(self) -> str:
        return self.bundle

    def localizedName(self) -> str:
        return self.bundle

    def processIdentifier(self) -> int:
        return self.pid

    def bundleURL(self) -> _Url:
        return _Url(f"/Applications/{self.bundle}.app")

    def activationPolicy(self) -> int:
        return 0


class _Windows:
    kCGWindowListOptionOnScreenOnly = 1
    kCGWindowListExcludeDesktopElements = 16
    kCGWindowLayer = _LAYER
    kCGWindowOwnerPID = _PID
    kCGWindowNumber = "kCGWindowNumber"
    kCGWindowBounds = "kCGWindowBounds"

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
    assert frontmost.frontmost_app() == AppInfo(
        42, "test.editor", "test.editor", "", "/Applications/test.editor.app", True
    )
    assert frontmost.front_pid() == 42
    assert windows.options == 1 | 16

    # The next call sees the switch: nothing is cached in the adapter.
    moved: list[dict[str, object]] = [{_LAYER: 0, _PID: 43}]
    windows.windows = moved
    assert frontmost.frontmost_app() is None  # owner already gone
    windows.windows = []
    assert frontmost.frontmost_app() is None
    windows.windows = None
    assert frontmost.frontmost_app() is None


def _driver(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mac: FakeMac) -> MacDriver:
    driver = MacDriver(tmp_path)
    monkeypatch.setattr(driver, "_interfaces", lambda: (NoWindowAX(), None, None, mac, mac))
    return driver


def test_identify_and_focus_use_the_live_front_app(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    editor = FakeApp("test.editor", 7)
    mac = FakeMac([editor], editor)
    driver = _driver(monkeypatch, tmp_path, mac)
    assert driver.identify(None) == "test.editor"

    # Focusing by bundle id re-reads the running list (lsappinfo) on every
    # call, so an app launched after the first read is found on the next one.
    with pytest.raises(DesktopError, match="not running"):
        driver.focus("test.later")
    later = FakeApp("test.later", 8)
    mac.running_apps.append(later)
    driver.focus("test.later")
    assert mac.front is later
    assert mac.list_reads == 2


def test_no_front_app_fails_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    driver = _driver(monkeypatch, tmp_path, FakeMac([FakeApp("test.editor", 7)], None))
    with pytest.raises(DesktopError, match="no front Mac app"):
        driver.identify(None)
    with pytest.raises(DesktopError, match="no front Mac app"):
        driver.focus("test.editor")
    snapshot = Snapshot("test.editor", 7, AxNode("AXButton", 42, title="Send"), False)
    with pytest.raises(DesktopError, match="no front Mac app"):
        driver.prepare(snapshot, 42, Step(action="click", ref="a1"), lambda: True)


def test_prepare_rejects_a_target_app_that_moved_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Snapshot was TextEdit and TextEdit is gone; the target moved. A target
    # that merely sits behind another app is fine (task 138).
    other = FakeApp("test.other", 9)
    driver = _driver(monkeypatch, tmp_path, FakeMac([other], other))
    monkeypatch.setattr(driver, "_pid", 7)
    snapshot = Snapshot("test.editor", 7, AxNode("AXButton", 42, title="Send"), False)
    with pytest.raises(DesktopError, match="changed while waiting"):
        driver.prepare(snapshot, 42, Step(action="click", ref="a1"), lambda: True)


def test_window_of_takes_the_first_layer_zero_window_of_the_pid() -> None:
    from maxd.desktop.front import window_of

    bounds = {"X": 10, "Y": 20, "Width": 800, "Height": 600}
    windows: list[dict[str, object]] = [
        {_LAYER: 24, _PID: 42, "n": 1, "b": bounds},
        {_LAYER: 0, _PID: 43, "n": 2, "b": bounds},
        {_LAYER: 0, _PID: 42, "n": 3, "b": bounds},
        {_LAYER: 0, _PID: 42, "n": 4, "b": bounds},
    ]
    assert window_of(windows, _LAYER, _PID, "n", "b", 42) == (3, (10.0, 20.0, 800.0, 600.0))
    assert window_of(windows, _LAYER, _PID, "n", "b", 99) is None
    # A malformed first window answers None, never the window behind it.
    windows[2] = {_LAYER: 0, _PID: 42, "n": 3, "b": {"X": 0}}
    assert window_of(windows, _LAYER, _PID, "n", "b", 42) is None
    windows[2] = {_LAYER: 0, _PID: 42, "n": True, "b": bounds}
    assert window_of(windows, _LAYER, _PID, "n", "b", 42) is None
