"""Integration tests: dropping files on a page with only a drop zone (task 504).

Bundled Chromium, headless, against a local page that has a drop zone and
no file input, with the real approval gate, broker and policy store. The
page's own ``ondrop`` writes each file's name and size, so a passing test
is the page's listener reading the approved bytes.
"""

import asyncio
import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.browser_upload_checks import NO_DROP_TARGET
from maxd.agent.tools.registry import ToolResult
from maxd.browser.driver import drop as drop_driver
from support.browser_verify import make_service, open_page, wait_pending
from support.policy_fixture import PolicyFixture

#: The report the page makes as a ``blob:`` download: 1226 bytes,
#: credited to the page that made it (task 398) when the page is
#: served over http. A ``data:`` link would record no site, so
#: dropping it back would ask, and a ``blob:`` made on a ``file:``
#: page carries a null origin, so it would ask too.
_PAGE = """<!doctype html><title>Drop</title>
<a id="report" download="report.csv">Get report</a>
<div id="zone" role="button" aria-label="Drop files here"
  ondragover="event.preventDefault()"
  ondrop="dropped.textContent = [...event.dataTransfer.files]
    .map((file) => file.name + ':' + file.size).join(',')">Drop files here</div>
<div id="dropped">nothing dropped</div>
<script>
report.href = URL.createObjectURL(new Blob(
  ["day,steps\\n" + "2026-12-11,9000\\n".repeat(76)], {type: "text/csv"}));
</script>"""


class _Site(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = _PAGE.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def _serve() -> Generator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def _ref(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}"[^\n]*?\[ref=((?:f\d+)?e\d+)\]', view)
    assert match is not None, f"no {role} {name!r} in view:\n{view}"
    return match.group(1)


async def _click(tools: BrowserTools, run: RunContext, role: str, name: str) -> str:
    looked = await tools.look(run, {})
    assert not looked.is_error, looked.text
    acted = await tools.act(
        run, {"steps": [{"action": "click", "ref": _ref(looked.text, role, name)}]}
    )
    assert not acted.is_error, acted.text
    return acted.text


def _owner_file(tmp_path: Path) -> Path:
    notes = tmp_path / "Documents" / "notes.txt"
    notes.parent.mkdir()
    notes.write_text("owner's own notes")
    return notes


async def _asking_drop(
    files: BrowserFileTools, run: RunContext, path: Path, zone: str
) -> asyncio.Task[ToolResult]:
    """Start a drop of ``path`` on ``zone``; its card is waiting when this returns."""
    return asyncio.create_task(files.upload(run, {"files": [str(path)], "ref": zone, "drop": True}))


def _decide(fixture: PolicyFixture, approval_id: str, allow: bool) -> None:
    assert fixture.broker.decide(approval_id, allow, fixture.device_id, None) is not None


def test_a_run_file_drops_on_the_zone_without_asking(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        full_auto = fixture.run("full_auto")
        try:
            navigated = await tools.navigate(full_auto, {"url": url})
            assert not navigated.is_error, navigated.text
            downloaded = await _click(tools, full_auto, "link", "Get report")
            assert "downloaded a file" in downloaded
            looked = await tools.look(full_auto, {})
            dropped = await files.upload(
                full_auto,
                {
                    "files": ["report.csv"],
                    "ref": _ref(looked.text, "button", "Drop files here"),
                    "drop": True,
                },
            )
            assert not dropped.is_error, dropped.text
            assert dropped.text.startswith("Max dropped")
            assert "Look at the page" in dropped.text
            assert fixture.store.list(["pending", "allowed"], 10) == []
            assert "report.csv:1226" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    with _serve() as url:
        asyncio.run(run(url))


def test_an_owner_file_asks_even_in_full_auto_and_names_the_zone(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        full_auto = fixture.run("full_auto")
        other = _owner_file(tmp_path)
        page = tmp_path / "drop.html"
        page.write_text(_PAGE)
        try:
            view = await open_page(service, full_auto, page)
            asking = await _asking_drop(
                files, full_auto, other, _ref(view, "button", "Drop files here")
            )
            approval = await wait_pending(fixture)
            rows = {detail.label: detail.value for detail in approval.details}
            assert approval.tool == "browser_upload"
            assert approval.category == "send"
            assert rows["Action"] == "drop"
            assert rows["Control"] == 'button "Drop files here"'
            assert rows["Files"] == f"{other} (17 bytes)"
            _decide(fixture, approval.id, True)
            dropped = await asking
            assert not dropped.is_error, dropped.text
            assert "notes.txt:17" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_denied_card_drops_nothing(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        ask_risky = fixture.run("ask_risky")
        other = _owner_file(tmp_path)
        page = tmp_path / "drop.html"
        page.write_text(_PAGE)
        try:
            view = await open_page(service, ask_risky, page)
            asking = await _asking_drop(
                files, ask_risky, other, _ref(view, "button", "Drop files here")
            )
            approval = await wait_pending(fixture)
            _decide(fixture, approval.id, False)
            dropped = await asking
            assert dropped.is_error and "did not approve" in dropped.text
            assert "nothing dropped" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_drop_that_never_reaches_the_page_is_not_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No record is not a success: a page that swallows the drop must read as
    unconfirmed, and the result must not claim the files were given."""

    async def run() -> None:
        monkeypatch.setattr(drop_driver, "_DROP", "(node) => true")
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        ask_risky = fixture.run("ask_risky")
        other = _owner_file(tmp_path)
        page = tmp_path / "drop.html"
        page.write_text(_PAGE)
        try:
            view = await open_page(service, ask_risky, page)
            asking = await _asking_drop(
                files, ask_risky, other, _ref(view, "button", "Drop files here")
            )
            approval = await wait_pending(fixture)
            _decide(fixture, approval.id, True)
            dropped = await asking
            assert dropped.is_error and "could not confirm" in dropped.text
            assert "nothing dropped" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_drop_without_a_ref_is_refused(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        try:
            full_auto = fixture.run("full_auto")
            refused = await files.upload(full_auto, {"files": ["report.csv"], "drop": True})
            assert refused.is_error and refused.text == NO_DROP_TARGET
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    asyncio.run(run())


def test_a_ref_outside_the_latest_view_is_refused(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        full_auto = fixture.run("full_auto")
        page = tmp_path / "drop.html"
        page.write_text(_PAGE)
        try:
            await open_page(service, full_auto, page)
            refused = await files.upload(
                full_auto, {"files": ["report.csv"], "ref": "e999", "drop": True}
            )
            assert refused.is_error and "Look again and use an element" in refused.text
        finally:
            await service.close()

    asyncio.run(run())
