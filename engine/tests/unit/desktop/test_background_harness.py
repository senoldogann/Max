"""Shared fakes for the background dispatch tests (task 609).

One desk: a target editor (pid 7), another app (pid 9), Max itself
(pid 5), a fake cua-driver, a boolean presence stub and an AX stub
whose focused app/element and control window frame a test can move.
"""

from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path

import pytest

from maxd.desktop.cua import Arguments, CuaResult, DriverRefused, NoDriver
from maxd.desktop.escape_stop import BorrowedInput
from maxd.desktop.input import Step
from maxd.desktop.mac import MacDriver
from maxd.desktop.service import Snapshot
from maxd.desktop.view import AxNode, Frame
from support.fake_mac import FakeApp, FakeEvents, FakeMac


class PresenceStub:
    def __init__(self, away: bool) -> None:
        self.away_now = away
        self.notes: list[tuple[float, float]] = []

    def away(self) -> bool:
        return self.away_now

    def note_owner_return(self) -> None:
        self.away_now = False

    def note_own_input(self, began: float, ended: float) -> None:
        self.notes.append((began, ended))


class CuaStub:
    def __init__(self, refuse: dict[str, str] | None = None, refuse_after: int = 0) -> None:
        self.alive = True
        self.calls: list[tuple[str, Arguments]] = []
        self.refuse = refuse or {}
        self.refuse_after = refuse_after
        self.close_calls = 0
        self.stop_serve_calls = 0
        self._sent: dict[str, int] = {}

    def call(self, tool: str, arguments: Arguments) -> CuaResult:
        self.calls.append((tool, arguments))
        if tool in self.refuse and self._sent.get(tool, 0) >= self.refuse_after:
            raise DriverRefused(f"refused {tool}", self.refuse[tool])
        self._sent[tool] = self._sent.get(tool, 0) + 1
        structured: dict[str, object] = {}
        if tool == "get_window_state":
            structured = {
                "window_bounds": {"x": 0, "y": 0, "width": 800, "height": 600},
                "screenshot_width": 800,
            }
        return CuaResult("", False, None, "confirmed", None, structured)

    def close(self) -> None:
        self.close_calls += 1
        self.alive = False

    def stop_serve(self) -> None:
        self.stop_serve_calls += 1


class FakeAXValue:
    def __init__(self, pair: tuple[float, float], kind: int) -> None:
        self.pair, self.kind = pair, kind


class AXStub:
    """AX where press/type fall back to events unless told to handle them."""

    kAXValueCGPointType = 1
    kAXValueCGSizeType = 2

    def __init__(self, element: object, press: int = -25206, typing: int = -25208) -> None:
        self.element, self.press, self.typing = element, press, typing
        self.root, self.window, self.system = object(), object(), object()
        self.focused_app = object()
        self.focused_element: object = element
        self.focused_app_pid = 7
        #: The control's AXWindow frame; matches the fake window server.
        self.window_frame: tuple[float, float, float, float] | None = (0.0, 0.0, 800.0, 600.0)

    def AXIsProcessTrusted(self) -> bool:
        return True

    def AXUIElementCopyMultipleAttributeValues(
        self, element: object, names: list[str], options: int, out: None
    ) -> tuple[int, list[object] | None]:
        return -25212, None

    def AXUIElementCopyAttributeValues(
        self, element: object, name: str, start: int, count: int, out: None
    ) -> tuple[int, list[object] | None]:
        return -25212, None

    def AXUIElementCopyActionNames(
        self, element: object, out: None
    ) -> tuple[int, list[str] | None]:
        return -25212, None

    def AXUIElementCreateApplication(self, pid: int) -> object:
        return self.root

    def AXUIElementCreateSystemWide(self) -> object:
        return self.system

    def AXUIElementSetMessagingTimeout(self, element: object, timeout: float) -> int:
        return 0

    def AXUIElementCopyAttributeValue(
        self, element: object, name: str, out: None
    ) -> tuple[int, object]:
        if name == "AXFocusedApplication":
            return 0, self.focused_app
        if name == "AXFocusedUIElement":
            return 0, self.focused_element
        if name == "AXFocusedWindow":
            return 0, self.window
        if name == "AXWindow":
            return 0, self.window if self.window_frame is not None else None
        if element is self.window and self.window_frame is not None:
            x, y, width, height = self.window_frame
            if name == "AXPosition":
                return 0, FakeAXValue((x, y), self.kAXValueCGPointType)
            if name == "AXSize":
                return 0, FakeAXValue((width, height), self.kAXValueCGSizeType)
        return 0, None

    def AXUIElementGetPid(self, element: object, out: None) -> tuple[int, int]:
        return 0, self.focused_app_pid

    def AXValueGetType(self, raw: object) -> int:
        return raw.kind if isinstance(raw, FakeAXValue) else 0

    def AXValueGetValue(
        self, raw: object, kind: int, out: None
    ) -> tuple[bool, tuple[float, float] | None]:
        if isinstance(raw, FakeAXValue) and raw.kind == kind:
            return True, raw.pair
        return False, None

    def AXUIElementCopyElementAtPosition(
        self, element: object, x: float, y: float, out: None
    ) -> tuple[int, object]:
        return 0, self.element

    def AXUIElementPerformAction(self, element: object, action: str) -> int:
        return self.press

    def AXUIElementSetAttributeValue(
        self, element: object, attribute: str, value: str | bool
    ) -> int:
        return self.typing if attribute == "AXSelectedText" else 0


class PathsDesk:
    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        *,
        front: str = "test.other",
        cua_state: CuaStub | NoDriver | None = None,
        away: bool = False,
        node: AxNode | None = None,
        bundle: str = "test.editor",
        press: int = -25206,
        typing: int = -25208,
    ) -> None:
        self.editor = FakeApp(bundle, 7)
        self.other = FakeApp("test.other", 9)
        self.max_app = FakeApp("dev.senoldogan.max", 5)
        fronts = {"test.other": self.other, "dev.senoldogan.max": self.max_app}
        self.mac = FakeMac([self.editor, self.other, self.max_app], fronts[front])
        self.events = FakeEvents()
        self.borrow = BorrowedInput()
        monkeypatch.setattr(
            "maxd.desktop.background.borrowed_input", lambda: nullcontext(self.borrow)
        )
        self.element = object()
        self.node = node or AxNode(
            "AXButton", 42, title="Send", frame=Frame(100, 100, 50, 20),
            actions=("AXPress",),
        )  # fmt: skip
        self.presence = PresenceStub(away)
        self.live: Callable[[], bool] = lambda: True
        self.driver = MacDriver(tmp_path)
        self.ax = AXStub(self.element, press, typing)
        monkeypatch.setattr(
            self.driver,
            "_interfaces",
            lambda: (self.ax, self.events, None, self.mac, self.mac),
        )
        monkeypatch.setattr(self.driver, "_pid", 7)
        monkeypatch.setattr(self.driver, "_elements", {42: (self.element, self.node)})

        def guard(*args: object, tainted: bool = False) -> AxNode:
            return self.node

        def noop(*args: object) -> None:
            return None

        monkeypatch.setattr("maxd.desktop.mac.guard_control", guard)
        monkeypatch.setattr("maxd.desktop.mac.guard_app_input", noop)
        monkeypatch.setattr("maxd.desktop.mac.settle", noop)
        monkeypatch.setattr("maxd.desktop.mac.FOCUS_SETTLE_SECONDS", 0.05)
        monkeypatch.setattr("maxd.desktop.launch.FOCUS_POLL_SECONDS", 0.005)
        self.driver.paths.presence = self.presence
        self.driver.paths.clock = lambda: 100.0
        if cua_state is not None:
            self.driver.paths.cua_state = cua_state
        self.bundle = bundle

    def act(self, step: Step) -> str | None:
        snapshot = Snapshot(self.bundle, 7, self.node, False)
        if step.action in {"menu", "key_combo"}:
            prepared = self.driver.prepare_app(snapshot, step, lambda: self.live())
        else:
            prepared = self.driver.prepare(snapshot, 42, step, lambda: self.live())
        return prepared.act()
