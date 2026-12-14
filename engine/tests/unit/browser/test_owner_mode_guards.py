"""Unit tests: owner-mode guards from the task 554 review.

Dialogs in the owner's tabs stay the owner's, downloads from Max's tabs
are refused in owner mode, extension tools refuse there, and an attach
failure is a tool result, never an escaped exception.
"""

import asyncio
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import BrowserContext, Dialog, Page

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_extensions import BrowserExtensionTools
from maxd.agent.tools.dispatch import call_registry
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.browser.driver import BrowserConfig, BrowserDriverError
from maxd.browser.driver.attach import AttachError
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.owner_tabs import OwnerTabGuard
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.live.browser_capture import BrowserCapture
from maxd.live.browser_cdp import NoPage
from support.gates import FullAutoGate

_RUN = RunContext("run-a", "full_auto", None, "chat")


class _FakeDialog:
    def __init__(self) -> None:
        self.answered: list[str] = []

    async def accept(self) -> None:
        self.answered.append("accept")

    async def dismiss(self) -> None:
        self.answered.append("dismiss")


class _FakePage:
    def __init__(self) -> None:
        self.handlers: dict[str, list[object]] = {}

    def on(self, event: str, handler: object) -> None:
        self.handlers.setdefault(event, []).append(handler)


class _FakeContext:
    def __init__(self, pages: list[_FakePage]) -> None:
        self.pages = pages
        self.handlers: dict[str, list[object]] = {}

    def on(self, event: str, handler: object) -> None:
        self.handlers.setdefault(event, []).append(handler)


def test_owner_tab_dialogs_stay_for_the_owner() -> None:
    """Task 554 review: every page in the owner's Chrome, existing and
    created after attach, carries a handler that claims the dialog
    without answering it, so Playwright never auto-dismisses an owner's
    confirm() or accepts their beforeunload."""
    existing = _FakePage()
    context = _FakeContext([existing])
    OwnerTabGuard(cast(BrowserContext, context))
    later = _FakePage()
    for handler in context.handlers["page"]:
        handler(cast(Page, later))  # type: ignore[operator]
    for page in (existing, later):
        dialog = _FakeDialog()
        assert len(page.handlers["dialog"]) == 1
        for handler in page.handlers["dialog"]:
            handler(cast(Dialog, dialog))  # type: ignore[operator]
        assert dialog.answered == []


class _FakeCdp:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, object]]] = []
        self.handlers: dict[str, list[object]] = {}

    async def send(self, method: str, params: dict[str, object]) -> dict[str, object]:
        self.sent.append((method, params))
        return {}

    def on(self, event: str, handler: object) -> None:
        self.handlers.setdefault(event, []).append(handler)


class _DownloadPage(_FakePage):
    def __init__(self, cdp: _FakeCdp) -> None:
        super().__init__()
        self.context = self
        self._cdp = cdp

    async def new_cdp_session(self, page: object) -> _FakeCdp:
        return self._cdp


class _FakeDownload:
    url = "https://example.com/report.pdf"
    suggested_filename = "report.pdf"

    def __init__(self) -> None:
        self.cancelled = False
        self.deleted = False

    async def cancel(self) -> None:
        self.cancelled = True

    async def delete(self) -> None:
        self.deleted = True


def test_owner_mode_download_is_cancelled_and_reported(tmp_path: Path) -> None:
    """Task 554 review: a fake CDP download from a Max tab in owner mode
    is cancelled at downloadWillBegin and reported once, even when
    Playwright's download event also fires; nothing is saved."""
    notes: list[str] = []
    config = BrowserConfig(
        profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs", mode="owner"
    )
    files = RunFiles(config, lambda run_id, text: notes.append(text))
    cdp = _FakeCdp()
    page = _DownloadPage(cdp)

    async def run() -> None:
        files.watch("run-a", cast(Page, page))
        await files.track("run-a", cast(Page, page))
        begin = cdp.handlers["Page.downloadWillBegin"][0]
        begin(  # type: ignore[operator]
            {
                "guid": "guid-1",
                "url": "https://example.com/report.pdf",
                "suggestedFilename": "report.pdf",
            }
        )
        await asyncio.sleep(0)
        download = _FakeDownload()
        for handler in page.handlers["download"]:
            handler(download)  # type: ignore[operator]
        await files.finish("run-a", 1.0)
        assert download.cancelled and download.deleted

    asyncio.run(run())
    assert ("Browser.cancelDownload", {"guid": "guid-1"}) in cdp.sent
    assert files.started("run-a") == 1
    assert len(notes) == 1
    # Task 554 round 2: the cancel races the transfer, so the notice
    # must not promise the file was kept out of the owner's folder.
    assert "cancelled it as soon as it started" in notes[0]
    assert "a small file may already have been saved by Chrome" in notes[0]
    assert "Downloads work in Max's own Chrome" in notes[0]
    assert not (tmp_path / "runs").exists()


def test_owner_mode_download_that_finished_first_is_reported_saved(tmp_path: Path) -> None:
    """Task 554 round 2 review: Browser.cancelDownload is sent after
    Page.downloadWillBegin, so a small file can finish first and stay
    in the owner's downloads folder. A later downloadProgress with
    state=completed for the refused guid must say Chrome saved it
    there, and a late Playwright download event must not report the
    same download a second time."""
    notes: list[str] = []
    config = BrowserConfig(
        profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs", mode="owner"
    )
    files = RunFiles(config, lambda run_id, text: notes.append(text))
    cdp = _FakeCdp()
    page = _DownloadPage(cdp)

    async def run() -> None:
        files.watch("run-a", cast(Page, page))
        await files.track("run-a", cast(Page, page))
        begin = cdp.handlers["Page.downloadWillBegin"][0]
        begin(  # type: ignore[operator]
            {
                "guid": "guid-1",
                "url": "https://example.com/report.pdf",
                "suggestedFilename": "report.pdf",
            }
        )
        progress = cdp.handlers["Page.downloadProgress"][0]
        progress({"guid": "guid-1", "state": "completed"})  # type: ignore[operator]
        download = _FakeDownload()
        for handler in page.handlers["download"]:
            handler(download)  # type: ignore[operator]
        await files.finish("run-a", 1.0)
        assert download.cancelled and download.deleted

    asyncio.run(run())
    assert files.started("run-a") == 1
    assert len(notes) == 2
    assert "cancelled it as soon as it started" in notes[0]
    assert "saved by Chrome to your downloads folder" in notes[1]
    assert "report.pdf" in notes[1]


def test_extension_tools_refuse_in_owner_mode(tmp_path: Path) -> None:
    """Task 554 review: extension tools refuse in owner mode before any
    gate card, and reading the service's extensions makes no session."""
    config = BrowserConfig(
        profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs", mode="owner"
    )
    service = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
    assert service.extensions is service.extensions
    assert service._pool.made() == ()  # pyright: ignore[reportPrivateUsage]
    tools = BrowserExtensionTools.on_this_mac(service, FullAutoGate())  # type: ignore[arg-type]

    async def run() -> None:
        for result in (
            await tools.load(_RUN, {"path": str(tmp_path)}),
            await tools.listed(_RUN, {}),
            await tools.remove(_RUN, {"extension_id": "a" * 32}),
        ):
            assert result.is_error
            assert "Extensions load only in Max's own Chrome" in result.text
        await service.close()

    asyncio.run(run())


def test_navigate_attach_failure_is_a_tool_result(tmp_path: Path) -> None:
    """Task 554 review: saved owner mode with no Chrome running answers
    browser_navigate with what to do, not an escaped AttachError."""
    config = BrowserConfig(
        profile_dir=tmp_path / "profile",
        runs_dir=tmp_path / "runs",
        mode="owner",
        owner_chrome_dir=tmp_path / "no-chrome",
    )
    service = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
    tools = BrowserTools(service, FullAutoGate())  # type: ignore[arg-type]

    async def run() -> None:
        result = await tools.navigate(_RUN, {"url": "https://example.com/"})
        assert result.is_error
        assert "Chrome is not running" in result.text
        await service.close()

    asyncio.run(run())


def test_look_attach_failure_is_a_tool_result_through_the_registry(tmp_path: Path) -> None:
    """Task 554 round 2 review: scheduled replay calls the browser
    tools' registry directly (no dispatch wrapper), so a look whose
    attach fails because the owner quit Chrome mid-replay must come
    back as a failed tool result, not an escaped AttachError."""
    config = BrowserConfig(
        profile_dir=tmp_path / "profile",
        runs_dir=tmp_path / "runs",
        mode="owner",
        owner_chrome_dir=tmp_path / "no-chrome",
    )
    service = BrowserService(config, None, HANDOFF_KEEP_SECONDS)
    tools = BrowserTools(service, FullAutoGate())  # type: ignore[arg-type]

    async def run() -> None:
        result = await tools.registry().call(_RUN, "browser_look", {})
        assert result.is_error
        assert "Chrome is not running" in result.text
        await service.close()

    asyncio.run(run())


def test_local_mcp_turns_a_driver_error_into_a_tool_error() -> None:
    """Task 554 review: an unexpected BrowserDriverError escaping a tool
    (a mid-run disconnect) becomes a tool error in LocalMcp.call_tool."""

    async def boom(run: RunContext, arguments: JsonObject) -> ToolResult:
        raise AttachError("Chrome did not accept the connection")

    registry = ToolRegistry(((ToolSpec("browser_navigate", "x", {}), boom),))
    result = asyncio.run(call_registry(registry, _RUN, "browser_navigate", {}))
    assert result.is_error
    assert "Chrome did not accept the connection" in result.text


def test_live_capture_attach_failure_is_no_page() -> None:
    """Task 554 review: the live capture start turns an attach failure
    into NoPage instead of escaping."""

    async def provider() -> object:
        raise BrowserDriverError("Chrome is not running")

    capture = BrowserCapture()
    capture._session = provider  # type: ignore[assignment]  # pyright: ignore[reportPrivateUsage]
    with pytest.raises(NoPage):
        asyncio.run(capture._start_capture(640, 400, None))  # pyright: ignore[reportPrivateUsage]
