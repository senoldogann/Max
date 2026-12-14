"""Task 606: see text drawn into a native canvas with no semantic text nodes.

Only run on an unlocked test Mac with Accessibility and Screen Recording.
The app and its text are synthetic; no existing windows are read by this test.
"""

import asyncio
import io
import plistlib
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest
from PIL import Image

from maxd.agent.run_context import RunContext
from maxd.agent.tools.desktop import DesktopTools
from maxd.agent.tools.desktop_sight import mac_capture
from maxd.desktop.mac import MacDriver
from maxd.desktop.permissions import read_permissions
from maxd.desktop.service import DesktopService
from maxd.desktop.sight import MAX_EDGE, SPARSE_TEXT_LINES, useful_text_count
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires ScreenCaptureKit and Vision"),
]
_BUNDLE = "dev.senoldogan.max.canvasfixture"
_CANVAS = "MAX CANVAS SAMPLE"
_SWIFT = """
import AppKit

final class Canvas: NSView {
    override func draw(_ dirty: NSRect) {
        NSColor.white.setFill()
        NSBezierPath(rect: dirty).fill()
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 44, weight: .bold),
            .foregroundColor: NSColor.black
        ]
        ("MAX CANVAS SAMPLE" as NSString).draw(
            at: NSPoint(x: 24, y: 120), withAttributes: attributes
        )
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let bounds = NSRect(x: 100, y: 120, width: 580, height: 340)
let window = NSWindow(
    contentRect: bounds, styleMask: [.titled, .closable], backing: .buffered, defer: false
)
window.title = "Canvas fixture"
window.contentView = Canvas(frame: NSRect(origin: .zero, size: bounds.size))
window.makeKeyAndOrderFront(nil)
app.activate(ignoringOtherApps: true)
app.run()
"""


def _canvas_app(tmp_path: Path) -> Path:
    contents = tmp_path / "CanvasFixture.app" / "Contents"
    executable = contents / "MacOS" / "CanvasFixture"
    executable.parent.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": _BUNDLE,
                "CFBundleName": "CanvasFixture",
                "CFBundleExecutable": "CanvasFixture",
                "CFBundlePackageType": "APPL",
            }
        )
    )
    source = tmp_path / "Canvas.swift"
    source.write_text(_SWIFT)
    subprocess.run(["xcrun", "swiftc", str(source), "-o", str(executable)], check=True, timeout=60)
    return executable


def test_a_sparse_canvas_gives_a_picture_and_vision_reads_pixels(tmp_path: Path) -> None:
    permissions = read_permissions()
    if permissions.accessibility != "granted" or permissions.screen_recording != "granted":
        pytest.skip("Needs Accessibility and Screen Recording on the test Mac")
    executable = _canvas_app(tmp_path)
    run = RunContext("canvas-test", "full_auto", None, "canvas-chat")
    data_dir = tmp_path / "max-data"

    async def scenario() -> None:
        service = DesktopService(MacDriver(data_dir), monotonic)
        tools = DesktopTools(service, FullAutoGate(), mac_capture(data_dir)).registry()
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while True:
                    looked = await tools.call(run, "desktop_look", {"app": _BUNDLE})
                    if not looked.is_error:
                        break
                    if process.poll() is not None:
                        pytest.fail("The synthetic canvas exited before its window could be read.")
                    await asyncio.sleep(0.05)
            snapshot = service.held_snapshot(run.run_id)
            assert snapshot is not None and snapshot.pid == process.pid
            count = useful_text_count(snapshot.root)
            print(f"Synthetic canvas useful text lines: {count}")
            assert count < SPARSE_TEXT_LINES
            assert _CANVAS not in looked.text
            assert looked.images, looked.text
            assert looked.images[0].mime_type == "image/jpeg"
            with Image.open(io.BytesIO(looked.images[0].data)) as image:
                assert max(image.size) <= MAX_EDGE

            screenshot = await tools.call(run, "desktop_screenshot", {"app": _BUNDLE})
            assert not screenshot.is_error and screenshot.images, screenshot.text
            assert _CANVAS in screenshot.text
            assert '"box":' in screenshot.text
        finally:
            await service.close()

    with subprocess.Popen([str(executable)]) as process:
        try:
            asyncio.run(scenario())
        finally:
            if process.poll() is None:
                process.terminate()
