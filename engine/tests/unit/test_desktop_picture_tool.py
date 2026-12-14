"""Task 606: desktop tool routing for pictures without invoking native capture."""

import asyncio
from collections.abc import Callable
from time import monotonic

from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, ResolvedApp, Snapshot
from maxd.desktop.sight import Picture
from maxd.desktop.view import AxNode
from maxd.desktop.view.nodes import Frame
from support.gates import FullAutoGate

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat")


class PictureDriver:
    def __init__(self) -> None:
        self.reads: list[str | None] = []

    def identify(self, app: str | None) -> str:
        return app or "test.editor"

    def read(self, app: str | None) -> Snapshot:
        self.reads.append(app)
        return Snapshot("test.editor", 2, AxNode("AXWindow", 42), False)

    def window_key(self, app: str | None) -> int | None:
        raise AssertionError("picture tests cannot target an input ref")

    def resolve_open(self, app: str) -> ResolvedApp:
        raise AssertionError("picture tests cannot open apps")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("picture tests cannot send input")

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("picture tests cannot send input")

    def focus(self, app: str) -> str:
        raise AssertionError("picture tests cannot change focus")

    def open(self, app: str, live: Callable[[], bool]) -> str:
        raise AssertionError("picture tests cannot open apps")

    def restore_focus(self) -> str | None:
        raise AssertionError("picture tests cannot change focus")


def test_explicit_picture_cannot_read_a_password_manager() -> None:
    """Task 606: picture requests do not bypass app-level protections."""

    async def scenario() -> None:
        driver = PictureDriver()
        service = DesktopService(driver, monotonic)
        try:
            result = (
                await DesktopTools(service, FullAutoGate())
                .registry()
                .call(_RUN, "desktop_look", {"app": "com.apple.Passwords", "image": True})
            )
            assert result.is_error and "protected" in result.text.lower()
            assert driver.reads == []
            assert not result.images
        finally:
            await service.close()

    asyncio.run(scenario())


def test_sparse_window_adds_a_picture_but_rich_window_keeps_text() -> None:
    """Task 606: count in the focused window, not in the last diff or chrome."""

    class WindowDriver(PictureDriver):
        count = 2
        bounds = Frame(0, 0, 640, 480)

        def read(self, app: str | None) -> Snapshot:
            children = tuple(
                AxNode(
                    "AXStaticText", n + 4, title=f"Visible line {n}", value="", frame=self.bounds
                )
                for n in range(self.count)
            )
            root = AxNode("AXWindow", 42, title="Canvas", children=children, frame=self.bounds)
            return Snapshot("test.editor", 2, root, False)

    calls: list[tuple[str | None, Frame | None, bool]] = []

    def fixture(snapshot: Snapshot | None, region: Frame | None, *, with_ocr: bool) -> Picture:
        calls.append((snapshot.app if snapshot else None, region, with_ocr))
        return Picture(b"fixture image", WindowDriver.bounds, 640, 480)

    async def scenario() -> None:
        driver = WindowDriver()
        service = DesktopService(driver, monotonic)
        tools = DesktopTools(service, FullAutoGate(), fixture).registry()
        try:
            sparse = await tools.call(_RUN, "desktop_look", {})
            assert not sparse.is_error and sparse.images[0].mime_type == "image/jpeg"
            driver.count = 3
            assert not (await tools.call(_RUN, "desktop_look", {})).images
            assert not (await tools.call(_RUN, "desktop_look", {})).images
            explicit = await tools.call(_RUN, "desktop_look", {"image": True})
            assert not explicit.is_error and explicit.images
            named = await tools.call(_RUN, "desktop_screenshot", {"app": "test.editor"})
            assert not named.is_error and named.images
            region = await tools.call(
                _RUN, "desktop_screenshot", {"region": {"x": 1, "y": 2, "width": 64, "height": 48}}
            )
            assert not region.is_error and region.images
            whole = await tools.call(_RUN, "desktop_screenshot", {})
            assert not whole.is_error and whole.images
            assert calls == [
                ("test.editor", None, False),
                ("test.editor", None, False),
                ("test.editor", None, True),
                (None, Frame(1, 2, 64, 48), True),
                (None, None, True),
            ]
        finally:
            await service.close()

    asyncio.run(scenario())


def test_picture_is_withheld_if_permission_changes_during_capture() -> None:
    """Task 606: a finished native capture cannot outlive authorization."""

    alive = True

    class Gate(FullAutoGate):
        async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
            assert tool == "desktop_screenshot"
            return GateDecision(True, live=lambda: alive)

    def capture(snapshot: Snapshot | None, region: Frame | None, *, with_ocr: bool) -> Picture:
        nonlocal alive
        assert snapshot is None and region is None and with_ocr
        alive = False
        return Picture(b"fixture image", Frame(0, 0, 640, 480), 640, 480)

    async def scenario() -> None:
        service = DesktopService(PictureDriver(), monotonic)
        tools = DesktopTools(service, Gate(), capture).registry()
        try:
            result = await tools.call(_RUN, "desktop_screenshot", {})
            assert result.is_error and not result.images and not alive
        finally:
            await service.close()

    asyncio.run(scenario())
