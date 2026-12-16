"""Task 606: opt-in real Mac proof against an isolated, synthetic app only."""

import asyncio
import io
import os
import plistlib
import subprocess
import sys
from pathlib import Path
from time import monotonic
from uuid import uuid4

import pytest
from PIL import Image

from maxd.desktop.errors import DesktopError
from maxd.desktop.mac import MacDriver
from maxd.desktop.permissions import read_permissions
from maxd.desktop.service import DesktopService
from maxd.desktop.sight import MAX_EDGE
from maxd.desktop.sight_binding import PictureRequest
from support.waits import HANG_GUARD_SECONDS

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires ScreenCaptureKit and Vision"),
    pytest.mark.skipif(
        os.environ.get("MAX_TEST_MODEL_WINDOW") != "1",
        reason="opt in on an isolated Mac test account with MAX_TEST_MODEL_WINDOW=1",
    ),
]

_PRIMARY = "MAX CANVAS SAMPLE"
_OTHER = "SECOND CANVAS"
_RUN = "model-picture-smoke"
_SWIFT = """
import AppKit

final class Canvas: NSView {
    let words: String

    init(size: NSSize, words: String) {
        self.words = words
        super.init(frame: NSRect(origin: .zero, size: size))
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) {
        fatalError("not a storyboard canvas")
    }

    override func draw(_ dirtyRect: NSRect) {
        NSColor.white.setFill()
        NSBezierPath(rect: bounds).fill()
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 44, weight: .bold),
            .foregroundColor: NSColor.black
        ]
        (words as NSString).draw(at: NSPoint(x: 28, y: 120), withAttributes: attributes)
    }
}

func window(title: String, words: String) -> NSWindow {
    let area = NSRect(x: 100, y: 120, width: 580, height: 340)
    let window = NSWindow(
        contentRect: area, styleMask: [.titled, .closable], backing: .buffered, defer: false
    )
    window.title = title
    window.contentView = Canvas(size: area.size, words: words)
    return window
}

let controls = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let app = NSApplication.shared
app.setActivationPolicy(.regular)
let primary = window(title: "Primary fixture", words: "MAX CANVAS SAMPLE")
let second = window(title: "Second fixture", words: "SECOND CANVAS")
primary.makeKeyAndOrderFront(nil)
app.activate(ignoringOtherApps: true)

Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { _ in
    MainActor.assumeIsolated {
        if FileManager.default.fileExists(
            atPath: controls.appendingPathComponent("switch-window").path
        ) {
            if !second.isKeyWindow {
                second.makeKeyAndOrderFront(nil)
            }
            if second.isKeyWindow {
                _ = FileManager.default.createFile(
                    atPath: controls.appendingPathComponent("second-focused").path,
                    contents: nil
                )
            }
        } else if primary.isKeyWindow {
            _ = FileManager.default.createFile(
                atPath: controls.appendingPathComponent("first-focused").path,
                contents: nil
            )
        }
    }
}
app.run()
"""


def _canvas_app(tmp_path: Path, bundle: str) -> Path:
    contents = tmp_path / "ModelPictureFixture.app" / "Contents"
    executable = contents / "MacOS" / "ModelPictureFixture"
    executable.parent.mkdir(parents=True)
    (contents / "Info.plist").write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": bundle,
                "CFBundleName": "ModelPictureFixture",
                "CFBundleExecutable": "ModelPictureFixture",
                "CFBundlePackageType": "APPL",
            }
        )
    )
    source = tmp_path / "ModelPictureFixture.swift"
    source.write_text(_SWIFT, encoding="utf-8")
    subprocess.run(["xcrun", "swiftc", str(source), "-o", str(executable)], check=True, timeout=60)
    return executable


async def _wait_for_marker(process: subprocess.Popen[bytes], marker: Path) -> None:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not marker.is_file():
            assert process.poll() is None, "The synthetic fixture exited before getting focus."
            await asyncio.sleep(0.05)


def test_native_picture_reads_only_the_current_fixture_window(tmp_path: Path) -> None:
    # On a designated native runner, missing grants must fail rather than report success by skip.
    permissions = read_permissions()
    assert permissions.accessibility == "granted", "The test runner needs Accessibility."
    assert permissions.screen_recording == "granted", "The test runner needs Screen Recording."
    bundle = f"dev.senoldogan.fixture.modelpicture.{uuid4().hex}"
    executable = _canvas_app(tmp_path, bundle)
    controls = tmp_path / "controls"
    controls.mkdir()

    async def verify(process: subprocess.Popen[bytes]) -> None:
        service = DesktopService(MacDriver(tmp_path / "max-data"), monotonic)
        try:
            await _wait_for_marker(process, controls / "first-focused")
            look = await service.look(bundle, _RUN, str)
            assert _PRIMARY not in look, "Canvas text should not be in the accessibility look."
            request = PictureRequest(_RUN, bundle, service.epoch, True)
            picture = await service.model_picture(request, lambda: True)
            assert picture.ocr_available
            text = " ".join(line.text.upper() for line in picture.lines)
            assert _PRIMARY in text
            assert _OTHER not in text
            with Image.open(io.BytesIO(picture.jpeg)) as output:
                assert output.format == "JPEG"
                assert output.size == (picture.width, picture.height)
                assert max(output.size) <= MAX_EDGE

            # Change focus inside the synthetic app without refreshing the stored look.
            (controls / "switch-window").touch()
            await _wait_for_marker(process, controls / "second-focused")
            with pytest.raises(DesktopError, match="changed or could not be matched"):
                await service.model_picture(request, lambda: True)
        finally:
            await service.close()

    with subprocess.Popen([str(executable), str(controls)]) as process:
        try:
            asyncio.run(verify(process))
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
