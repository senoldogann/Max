"""Browser event interleavings from the task 409 state-machine audit."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page

from maxd.action_identity import TARGET_CHANGED
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.browser.driver import BrowserConfig, ChromeSession
from maxd.browser.driver.page_events import PageEvents
from maxd.browser.service import BrowserService
from maxd.json_types import JsonObject
from support.gates import FullAutoGate

_RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
_ID = _RUN.run_id
_PUBLIC = "https://shop.example/"


class _Page:
    def __init__(self) -> None:
        self.url = _PUBLIC
        self.closed = False
        self.listeners: dict[str, list[Callable[..., None]]] = {}
        self.context = self
        self.browser = self
        self.cancelled: list[str] = []
        self.main_frame = _MainFrame(self.url)

    def is_connected(self) -> bool:
        return True

    def is_closed(self) -> bool:
        return self.closed

    async def close(self) -> None:
        self.closed = True

    def on(self, name: str, callback: Callable[..., None]) -> None:
        self.listeners.setdefault(name, []).append(callback)

    def fire(self, name: str, *args: object) -> None:
        """Call every listener of ``name``, as Playwright does."""
        for callback in list(self.listeners[name]):
            callback(*args)

    def commit(self, response: "_LocalResponse") -> None:
        """A navigation that commits: its response, then Playwright's and Chrome's
        reports of the new document (review 523 r2)."""
        response.url = self.url
        self.fire("response", response)
        self.main_frame.url = self.url
        self.fire("framenavigated", self.main_frame)
        self.fire("Page.frameNavigated", {"frame": {"id": "main", "url": self.url}})

    def remove_listener(self, name: str, callback: Callable[..., None]) -> None:
        self.listeners[name].remove(callback)

    async def new_cdp_session(self, page: Page) -> "_Page":
        return self

    async def detach(self) -> None:
        return None

    async def send(self, method: str, *args: JsonObject) -> JsonObject:
        if method == "Browser.cancelDownload":
            self.cancelled.append(str(args[0]["guid"]))
        return {}

    async def aria_snapshot(self, mode: str, boxes: bool, timeout: int) -> str:
        return '- button "Private" [ref=e2] [box=10,100,80,32]'

    async def screenshot(self, type: str, timeout: int) -> bytes:
        return b"Private"

    async def evaluate(self, script: str) -> JsonObject:
        return {"title": "", "width": 1280, "height": 800, "scrollX": 0, "scrollY": 0}


class _MainFrame:
    parent_frame = None

    def __init__(self, url: str) -> None:
        self.url = url


class _Session(ChromeSession):
    async def start(self) -> None:
        """The fake already has a connected page."""

    @property
    def events(self) -> PageEvents:
        return self._events

    async def record(self, page: _Page) -> None:
        """Give the run ``page``, served from a public address as a real page would be."""
        tab = cast(Page, page)
        self._pages.record(_ID, tab)
        self._watch(_ID, tab)
        await self._events.track_opens(_ID, tab)
        page.commit(_PublicResponse())


def _config(path: Path) -> BrowserConfig:
    return BrowserConfig(profile_dir=path, runs_dir=path, max_download_bytes=10)


@pytest.mark.parametrize("tool", ["look", "find", "screenshot"])
@pytest.mark.parametrize(
    "redirect,reason",
    [("http://192.168.1.1/", "error [local_network]"), ("https://other.example/", TARGET_CHANGED)],
)
def test_redirect_after_gate(tmp_path: Path, tool: str, redirect: str, reason: str) -> None:
    """N-C1-1: the tab changes after the last tool check, before the driver read."""

    async def run() -> None:
        page = _Page()

        class Redirect(_Session):
            reads = 0

            async def current_url(self, run_id: str) -> str:
                url = await super().current_url(run_id)
                self.reads += 1
                if self.reads == 2:
                    page.url = redirect
                return url

        config = _config(tmp_path)
        session = Redirect(config)
        await session.record(page)
        browser = BrowserService(config, session, 60)
        tools = BrowserTools(browser, FullAutoGate())
        if tool == "screenshot":
            files = BrowserFileTools.on_this_mac(
                browser, FullAutoGate(), tmp_path, tmp_path / "data"
            )
            result = await files.screenshot(_RUN, {})
            assert not result.images and not list(tmp_path.rglob("*.png"))
        else:
            result = (
                await tools.look(_RUN, {})
                if tool == "look"
                else await tools.find(_RUN, {"text": "Private"})
            )
        assert result.is_error and reason in result.text
        assert "Private" not in result.text
        assert browser.view(_ID, str).issued_ref("e2") is None

    asyncio.run(run())


class _Dialog:
    type = "confirm"
    message = "Delete?"

    def __init__(self, page: _Page) -> None:
        self.page = page
        self.answer = ""

    async def accept(self) -> None:
        self.answer = "yes"

    async def dismiss(self) -> None:
        self.answer = "no"


def test_background_confirm(tmp_path: Path) -> None:
    """D11: only the committing tab may have its confirm accepted."""

    async def run() -> None:
        session = _Session(_config(tmp_path))
        page, other = _Page(), _Page()
        await session.record(page)
        page.fire("popup", other)
        events = session.events
        events.begin_act(_ID)
        events.allow_confirm(_ID, True)
        for tab, expected in ((page, "yes"), (other, "no")):
            dialog = _Dialog(tab)
            await cast(Callable[[_Dialog], Awaitable[None]], tab.listeners["dialog"][0])(dialog)
            assert dialog.answer == expected

    asyncio.run(run())


def test_unowned_popup(tmp_path: Path) -> None:
    """D10: a popup arriving after close must not outlive its run."""

    async def run() -> None:
        session = _Session(_config(tmp_path))
        page, popup = _Page(), _Page()
        await session.record(page)
        await session.close_page(_ID)
        page.fire("popup", popup)
        await asyncio.sleep(0)
        assert popup.closed

    asyncio.run(run())


@pytest.mark.parametrize("background", [True, False])
def test_unmatched_open(tmp_path: Path, background: bool) -> None:
    """D10: background opens and timed-out expectations cannot claim a later ad."""

    async def run() -> None:
        session = _Session(_config(tmp_path))
        page, other = _Page(), _Page()
        await session.record(page)
        events = session.events
        source = other if background else page
        if background:
            # A background tab the run holds, as a popup it kept would be.
            session._pages.keep(_ID, cast(Page, other))  # pyright: ignore[reportPrivateUsage]
        await events.track_opens(_ID, cast(Page, source))
        events.begin_act(_ID)
        source.fire("Page.windowOpen", {})
        events.end_act(_ID)
        if not background:
            await events.wait_expected(_ID, 0)
        assert not events.claim_expected(_ID)

    asyncio.run(run())


class _Download:
    url = _PUBLIC
    suggested_filename = "file.txt"

    def __init__(self, path: Path) -> None:
        self.source = path

    async def failure(self) -> str | None:
        return None

    async def path(self) -> Path:
        return self.source

    async def save_as(self, path: Path) -> None:
        path.write_bytes(self.source.read_bytes())

    async def delete(self) -> None:
        pass

    async def cancel(self) -> None:
        pass


def test_late_download(tmp_path: Path) -> None:
    """D12: a forgotten tab's download must not recreate state or save a file."""

    async def run() -> None:
        page = _Page()
        session = _Session(_config(tmp_path))
        await session.record(page)
        await session.close_page(_ID)
        source = tmp_path / "source"
        source.write_bytes(b"test")
        page.fire("download", _Download(source))
        await session.files.finish(_ID, 1)
        assert session.files.started(_ID) == 0
        assert not session.files.downloads_dir(_ID).exists()
        assert session.notices(_ID) == ()

    asyncio.run(run())


def test_same_name_downloads_each_enforce_cap(tmp_path: Path) -> None:
    """D12: a refused URL and name must not disable later progress checks."""

    async def run() -> None:
        page = _Page()
        session = _Session(_config(tmp_path))
        await session.record(page)
        await session.files.track(_ID, cast(Page, page))
        for guid in ("first", "second"):
            page.fire(
                "Page.downloadWillBegin",
                {"guid": guid, "url": _PUBLIC, "suggestedFilename": "file.txt"},
            )
            page.fire(
                "Page.downloadProgress", {"guid": guid, "state": "inProgress", "receivedBytes": 11}
            )
        await asyncio.sleep(0)
        assert page.cancelled == ["first", "second"]
        source = tmp_path / "source"
        source.write_bytes(b"small")
        page.fire("download", _Download(source))
        await session.files.finish(_ID, 1)
        assert (session.files.downloads_dir(_ID) / "file.txt").read_bytes() == b"small"
        assert "Max saved it" in str(session.notices(_ID)[0])

    asyncio.run(run())


class _LocalResponse:
    url = _PUBLIC
    service_worker = None
    parent_frame = None
    resource_type = "document"
    address = "192.168.1.1"

    def __init__(self) -> None:
        self.frame = self
        self.request = self

    def is_navigation_request(self) -> bool:
        return True

    async def server_addr(self) -> dict[str, str]:
        return {"ipAddress": self.address}


class _PublicResponse(_LocalResponse):
    address = "93.184.216.34"


def test_same_url_changes_server_during_capture(tmp_path: Path) -> None:
    """N-C1-1: the server can become local even when the visible URL stays public."""

    class Rebound(_Page):
        async def screenshot(self, type: str, timeout: int) -> bytes:
            self.commit(_LocalResponse())
            return b"Private"

    async def run() -> None:
        config = _config(tmp_path)
        session = _Session(config)
        await session.record(Rebound())
        browser = BrowserService(config, session, 60)
        files = BrowserFileTools.on_this_mac(browser, FullAutoGate(), tmp_path, tmp_path / "data")
        result = await files.screenshot(_RUN, {})
        assert result.is_error and "error [local_network]" in result.text
        assert not result.images and not list(tmp_path.rglob("*.png"))

    asyncio.run(run())
