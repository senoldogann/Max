"""Task 257 under owner control (task 227): uploads and screenshots on real Chromium.

``browser_upload`` sends files to the page, so it is refused while the owner
holds the run, and it answers a chooser that may have changed hands, so it
needs a view taken after the latest hand-back. ``browser_screenshot`` is such
a view: a look at the page clears the stale-view refusal.
"""

import asyncio
import re
from collections.abc import Callable
from pathlib import Path
from time import monotonic

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.owner_control import controlled_tools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, ResolvedApp, Snapshot
from support.gates import FullAutoGate

RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
OWNER = "error [owner_has_control]"
STALE = "error [view_before_release]"
PAGE = """<!doctype html><title>Upload</title>
<label>Attachment <input type="file" id="attachment"
  onchange="out.textContent = [...this.files].map((f) => f.name).join(',')">
</label>
<div id="out">nothing chosen</div>"""


class _NoDesktop:
    """A desktop driver the browser-only tests never reach."""

    def identify(self, app: str | None) -> str:
        raise AssertionError("desktop not used")

    def window_key(self, app: str | None) -> int | None:
        raise AssertionError("desktop not used")

    def resolve_open(self, app: str) -> ResolvedApp:
        raise AssertionError("desktop not used")

    def read(self, app: str | None) -> Snapshot:
        raise AssertionError("desktop not used")

    def focus(self, app: str) -> str:
        raise AssertionError("desktop not used")

    def open(self, app: str, live: Callable[[], bool]) -> str:
        raise AssertionError("desktop not used")

    def restore_focus(self) -> str | None:
        return None

    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("no menu or key_combo step in this test")

    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl:
        raise AssertionError("desktop not used")


def _browser(tmp_path: Path) -> BrowserService:
    config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True)
    return BrowserService(config, None, HANDOFF_KEEP_SECONDS)


def _attachment(view: str) -> JsonObject:
    match = re.search(r'- button "Attachment"[^\n]*?\[ref=(e\d+)\]', view)
    assert match is not None, view
    return {"steps": [{"action": "click", "ref": match.group(1)}]}


async def _call(tools: ToolRegistry, name: str, arguments: JsonObject) -> str:
    result = await tools.call(RUN, name, arguments)
    assert not result.is_error, (name, result.text)
    return result.text


async def _open_page(browser: BrowserService, tmp_path: Path) -> None:
    page = tmp_path / "upload.html"
    page.write_text(PAGE)
    await browser.session()
    await browser.view(RUN.run_id, str).navigate(page.as_uri())


def test_upload_is_refused_while_the_owner_holds_the_run(tmp_path: Path) -> None:
    async def run() -> None:
        browser = _browser(tmp_path)
        desktop = DesktopService(_NoDesktop(), monotonic)
        tools = controlled_tools(
            browser, desktop, FullAutoGate(), home=tmp_path, data_dir=tmp_path / "data"
        )
        notes = tmp_path / "notes.txt"
        notes.write_text("owner's notes")
        upload: JsonObject = {"files": [str(notes)]}
        control = browser.owner_control
        try:
            await _open_page(browser, tmp_path)
            opened = await _call(
                tools, "browser_act", _attachment(await _call(tools, "browser_look", {}))
            )
            assert "opened a file chooser" in opened
            control.take_over(RUN.run_id, "phone")
            refused = await tools.call(RUN, "browser_upload", upload)
            assert refused.is_error and refused.text.startswith(OWNER), refused.text
            assert "nothing chosen" in await _call(tools, "browser_look", {})
            control.hand_back(RUN.run_id, "phone")
            # The chooser may be the owner's now: the agent looks before answering it.
            stale = await tools.call(RUN, "browser_upload", upload)
            assert stale.is_error and stale.text.startswith(STALE), stale.text
            await _call(tools, "browser_look", {})
            await _call(tools, "browser_upload", upload)
            assert "notes.txt" in await _call(tools, "browser_look", {})
        finally:
            await desktop.close()
            await browser.close()

    asyncio.run(run())


def test_a_screenshot_after_a_release_is_a_fresh_view(tmp_path: Path) -> None:
    async def run() -> None:
        browser = _browser(tmp_path)
        desktop = DesktopService(_NoDesktop(), monotonic)
        tools = controlled_tools(
            browser, desktop, FullAutoGate(), home=tmp_path, data_dir=tmp_path / "data"
        )
        control = browser.owner_control
        try:
            await _open_page(browser, tmp_path)
            click = _attachment(await _call(tools, "browser_look", {}))
            control.take_over(RUN.run_id, "phone")
            control.hand_back(RUN.run_id, "phone")
            stale = await tools.call(RUN, "browser_act", click)
            assert stale.is_error and stale.text.startswith(STALE), stale.text
            shot = await tools.call(RUN, "browser_screenshot", {})
            assert not shot.is_error and shot.images, shot.text
            assert "opened a file chooser" in await _call(tools, "browser_act", click)
        finally:
            await desktop.close()
            await browser.close()

    asyncio.run(run())
