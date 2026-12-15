"""Task 606: a model-only native fixture follows the look and pointer lifetime."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from time import monotonic
from typing import cast

import pytest

from maxd.desktop.errors import DesktopError
from maxd.desktop.service import DesktopService
from maxd.desktop.sight import Picture
from maxd.desktop.sight_binding import PictureRequest, capture_while_hidden
from maxd.desktop.types import Driver, Snapshot
from maxd.desktop.view.nodes import AxNode, Frame
from support.waits import HANG_GUARD_SECONDS

_AREA = Frame(20, 40, 100, 80)
_SNAPSHOT = Snapshot("fixture.app", 7, AxNode("AXWindow", 42, frame=_AREA), False)
_PICTURE = Picture(b"fixture", _AREA, 100, 80)


class _Driver:
    def __init__(self) -> None:
        self.reads = 0
        self.captures = 0

    def read(self, app: str | None) -> Snapshot:
        self.reads += 1
        return _SNAPSHOT

    def model_picture(self, snapshot: Snapshot, *, read_text: bool) -> Picture:
        assert snapshot is _SNAPSHOT
        assert read_text
        self.captures += 1
        return _PICTURE


def test_picture_reuses_only_the_current_runs_approved_look() -> None:
    async def check() -> None:
        driver = _Driver()
        service = DesktopService(cast(Driver, driver), monotonic)
        try:
            _ = await service.look("fixture.app", "a", str)
            request = PictureRequest("a", "fixture.app", service.epoch, True)
            with pytest.raises(DesktopError, match="no longer approved"):
                await service.model_picture(request, lambda: False)
            with pytest.raises(DesktopError, match="Look at this window again"):
                await service.model_picture(
                    PictureRequest("b", "fixture.app", service.epoch, True), lambda: True
                )
            assert driver.captures == 0
            assert await service.model_picture(request, lambda: True) is _PICTURE
            assert driver.reads == driver.captures == 1
            service.invalidate()
            with pytest.raises(DesktopError, match="Look at this window again"):
                await service.model_picture(request, lambda: True)
            assert driver.captures == 1
        finally:
            await service.close()

    asyncio.run(check())


def test_cancellation_keeps_pointer_hidden_until_the_worker_finishes() -> None:
    async def check() -> None:
        entered = asyncio.Event()
        release = asyncio.Event()
        steps: list[str] = []

        @asynccontextmanager
        async def hidden() -> AsyncGenerator[None]:
            steps.append("hide")
            try:
                yield
            finally:
                steps.append("reveal")

        async def work() -> Picture:
            entered.set()
            await release.wait()
            steps.append("worker done")
            return _PICTURE

        task = asyncio.create_task(capture_while_hidden(hidden(), work))
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await entered.wait()
            task.cancel()
            assert steps == ["hide"]
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert steps == ["hide", "worker done", "reveal"]

    asyncio.run(check())


def test_result_is_discarded_if_the_approval_changes_during_capture() -> None:
    async def check() -> None:
        driver = _Driver()
        service = DesktopService(cast(Driver, driver), monotonic)
        try:
            _ = await service.look("fixture.app", "a", str)
            request = PictureRequest("a", "fixture.app", service.epoch, True)
            # The fixture flips permission after the fake worker runs. No
            # pixels should be published merely because it started approved.
            with pytest.raises(DesktopError, match="no longer approved"):
                await service.model_picture(request, lambda: driver.captures == 0)
            assert driver.captures == 1
        finally:
            await service.close()

    asyncio.run(check())
