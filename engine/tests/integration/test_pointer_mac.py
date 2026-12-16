"""The pointer panel on a real Mac (task 607): it shows, click-through
and always on top, and a model capture's hide bracket takes it off
screen before the picture, so the capture cannot contain it. The
owner's live view, which takes no bracket, keeps seeing it."""

import asyncio
import sys
from importlib import import_module
from typing import Any

import pytest

from maxd.desktop.pointer import PointerOverlay, command_for_step

pytestmark = [
    pytest.mark.mac,
    pytest.mark.skipif(sys.platform != "darwin", reason="requires a Mac desktop session"),
]


def _on_screen(pid: int) -> bool:
    quartz: Any = import_module("Quartz")
    windows: Any = quartz.CGWindowListCopyWindowInfo(
        quartz.kCGWindowListOptionOnScreenOnly, quartz.kCGNullWindowID
    )
    return any(window.get("kCGWindowOwnerPID") == pid for window in list(windows or []))


@pytest.mark.mac_tcc
def test_the_panel_shows_and_hides_for_a_model_capture() -> None:
    async def scenario() -> None:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "maxd.desktop.pointer_helper",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
        )
        overlay = PointerOverlay(enabled=True, spawn=lambda: process)
        try:
            await overlay.show(command_for_step("click", (200.0, 200.0), "Send", "en"))
            for _ in range(100):
                if _on_screen(process.pid):
                    break
                await asyncio.sleep(0.05)
            assert _on_screen(process.pid), "the pointer panel never came on screen"
            async with overlay.hidden():
                # Ordered out and acknowledged before the capture runs:
                # no on-screen window of the helper exists to capture.
                assert not _on_screen(process.pid)
            for _ in range(100):
                if _on_screen(process.pid):
                    break
                await asyncio.sleep(0.05)
            assert _on_screen(process.pid), "the pointer did not come back after the capture"
            await overlay.rest()
        finally:
            await overlay.aclose()

    asyncio.run(scenario())
