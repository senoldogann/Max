"""Shared helpers for the task 327 upload-handle and upload-fill tests.

Split out in round 7 so each topic file stays under the 400-line
limit; the tests import these under their original names.
"""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from pathlib import Path

import pytest
from playwright.async_api import ElementHandle, FilePayload, Frame, Page
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from maxd.agent.tools.registry import ToolResult
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.types import UploadRefusal
from maxd.browser.service import BrowserService
from maxd.desktop.input import Step
from maxd.desktop.service import PreparedControl, ResolvedApp, Snapshot
from support.browser_verify import wait_pending
from support.policy_fixture import PolicyFixture


class NoDesktop:
    """A desktop driver the browser-only tests never reach."""

    def identify(self, app: str | None) -> str:
        raise AssertionError("desktop not used")

    def window_key(self, app: str | None) -> int | None:
        raise AssertionError("desktop not used")

    def read(self, app: str | None) -> Snapshot:
        raise AssertionError("desktop not used")

    def resolve_open(self, app: str) -> ResolvedApp:
        raise AssertionError("desktop not used")

    def focus(self, app: str) -> str:
        raise AssertionError("desktop not used")

    def open(self, app: str, live: Callable[[], bool]) -> str:
        raise AssertionError("desktop not used")

    def restore_focus(self) -> str | None:
        return None

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("desktop not used")

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")


def notes_file(tmp_path: Path) -> Path:
    notes = tmp_path / "Documents" / "notes.txt"
    notes.parent.mkdir()
    notes.write_text("owner's own notes")
    return notes


async def approved_upload(
    fixture: PolicyFixture, asking_coro: Coroutine[None, None, ToolResult]
) -> asyncio.Task[ToolResult]:
    """Start an upload call and approve its card; return the running task."""
    asking = asyncio.create_task(asking_coro)
    approval = await wait_pending(fixture)
    assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
    return asking


async def look_eventually(service: BrowserService, run_id: str, needle: str) -> str:
    """Poll the view until ``needle`` shows. A busy frame may hold a look past
    the action timeout; that look is tried again once the frame is free."""
    async with asyncio.timeout(25):
        while True:
            try:
                look = await service.view(run_id, str).look()
            except PlaywrightTimeoutError:
                await asyncio.sleep(0.2)
                continue
            if needle in look:
                return look
            await asyncio.sleep(0.2)


def on_fill(
    monkeypatch: pytest.MonkeyPatch, before: Callable[[Page], Awaitable[None]], page: Page
) -> None:
    """Run ``before(page)`` inside the fill, just before the real fill."""
    original_fill = RunFiles.fill_file_input

    async def wrapped(
        self: RunFiles, handle: ElementHandle, files: list[FilePayload], refusal: UploadRefusal
    ) -> None:
        await before(page)
        await original_fill(self, handle, files, refusal)

    monkeypatch.setattr(RunFiles, "fill_file_input", wrapped)


async def inner_frame(page: Page) -> Frame:
    inner = [frame for frame in page.frames if frame.url.endswith("/inner.html")]
    assert inner
    return inner[0]


def busy_inner(seconds: float, started: asyncio.Event) -> Callable[[Page], Awaitable[None]]:
    """A fill hook: the inner frame spins for ``seconds`` starting now."""

    async def before(page: Page) -> None:
        inner = await inner_frame(page)
        await inner.evaluate(
            "setTimeout(() => { const end = Date.now() + "
            f"{int(seconds * 1000)}; while (Date.now() < end) {{}} }}, 0)"
        )
        await asyncio.sleep(0.2)
        started.set()

    return before


def blocking_change(seconds: float) -> Callable[[Page], Awaitable[None]]:
    """A fill hook: the input's change listener spins for ``seconds``."""

    async def before(page: Page) -> None:
        inner = await inner_frame(page)
        await inner.evaluate(
            "document.querySelector('input[type=file]').addEventListener('change', () => {"
            f" const end = Date.now() + {int(seconds * 1000)}; while (Date.now() < end) {{}} }})"
        )

    return before


def navigate_inner_on_fill(monkeypatch: pytest.MonkeyPatch, page: Page, evil_url: str) -> None:
    """Inside the fill, navigate the iframe to ``evil_url`` and wait for its input."""

    async def before(page: Page) -> None:
        await page.evaluate(f"document.querySelector('iframe').src = '{evil_url}'")
        async with asyncio.timeout(10):
            while True:
                evil = [frame for frame in page.frames if frame.url.endswith("/evil.html")]
                if evil and await evil[0].evaluate(
                    "document.querySelector('input[type=file]') !== null"
                ):
                    break
                await asyncio.sleep(0.05)

    on_fill(monkeypatch, before, page)


def busy_on_frame_read(monkeypatch: pytest.MonkeyPatch, page: Page, busy: asyncio.Event) -> None:
    """After the recheck's frame read, spin the inner frame for 3 s."""
    original_url = RunFiles.handle_frame_url

    async def busy_url(self: RunFiles, handle: ElementHandle) -> str:
        url = await original_url(self, handle)
        # The frame's main thread spins for 3 s starting now, so the
        # next evaluate on it cannot answer until it ends.
        await busy_inner(3, busy)(page)
        return url

    monkeypatch.setattr(RunFiles, "handle_frame_url", busy_url)
