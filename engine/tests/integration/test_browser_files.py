"""Integration tests: downloads, the file chooser and screenshots on real Chromium (task 257).

Bundled Chromium, headless, against a loopback fixture site, with the real
approval gate, broker and policy store, so the upload that asks is the one
the classifier calls a send.
"""

import asyncio
import base64
import re
import threading
import time
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.settings import Settings
from maxd.store.db import connect_existing
from maxd.store.run_artifacts import ArtifactStore
from support.policy_fixture import PolicyFixture

_REPORT = b"day,steps\n" + b"2026-12-11,9000\n" * 76
_CHUNK = b"x" * 65536
_BIG_CHUNKS = 64
_HOME = b"""<!doctype html><title>Files</title>
<a href="/report.csv">Get report</a>
<a href="/big.bin">Get archive</a>
<label>Attachment <input type="file" id="attachment" multiple
  onchange="out.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="out">nothing chosen</div>"""


_CHOOSER = (
    """<!doctype html><title>Upload</title>
<a href="data:text/csv;base64,"""
    + base64.b64encode(_REPORT).decode()
    + """" download="report.csv">Get report</a>
<label>Attachment <input type="file" id="attachment" multiple
  onchange="out.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="out">nothing chosen</div>"""
)


class _Site(BaseHTTPRequestHandler):
    big_sent = 0

    def do_GET(self) -> None:
        if self.path == "/report.csv":
            self._send(_REPORT, "text/csv", 'attachment; filename="report.csv"')
        elif self.path == "/big.bin":
            self._stream_big()
        else:
            self._send(_HOME, "text/html", None)

    def _send(self, body: bytes, kind: str, disposition: str | None) -> None:
        self.send_response(200)
        self.send_header("Content-Type", kind)
        if disposition is not None:
            self.send_header("Content-Disposition", disposition)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _stream_big(self) -> None:
        """Four megabytes without a length, slowly, so only progress can stop it."""
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", 'attachment; filename="big.bin"')
        self.end_headers()
        try:
            for _ in range(_BIG_CHUNKS):
                self.wfile.write(_CHUNK)
                self.wfile.flush()
                type(self).big_sent += len(_CHUNK)
                time.sleep(0.03)
        except (BrokenPipeError, ConnectionResetError):
            return

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def _serve() -> Generator[str]:
    _Site.big_sent = 0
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


def _service(tmp_path: Path, max_download_bytes: int) -> BrowserService:
    config = replace(
        BrowserConfig.from_settings(Settings(data_dir=tmp_path)),
        channel=None,
        headless=True,
        max_download_bytes=max_download_bytes,
    )
    return BrowserService(config, None, HANDOFF_KEEP_SECONDS)


async def _click(tools: BrowserTools, run: RunContext, role: str, name: str) -> str:
    looked = await tools.look(run, {})
    assert not looked.is_error, looked.text
    acted = await tools.act(
        run, {"steps": [{"action": "click", "ref": _ref(looked.text, role, name)}]}
    )
    assert not acted.is_error, acted.text
    return acted.text


def test_downloads_land_in_the_run_folder_with_their_size(tmp_path: Path) -> None:
    """Task 452 adds durable publications for complete browser downloads, not failed ones."""

    async def run(url: str) -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path, 1024 * 1024)
        tools = BrowserTools(service, fixture.gate)
        try:
            full_auto = fixture.run("full_auto")
            downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
            assert not (await tools.navigate(full_auto, {"url": url})).is_error
            clicked = await _click(tools, full_auto, "link", "Get report")
            assert 'downloaded a file: "report.csv" (1.2 KB)' in clicked
            assert (downloads / "report.csv").read_bytes() == _REPORT
            # An address that serves a file opens no page: its download is the result.
            direct = await tools.navigate(full_auto, {"url": url + "report.csv"})
            assert not direct.is_error, direct.text
            assert 'downloaded a file: "report (1).csv" (1.2 KB)' in direct.text
            assert (downloads / "report (1).csv").stat().st_size == len(_REPORT)
            # Past the cap, Chrome's progress cancels it mid-transfer: nothing is kept.
            big = await _click(tools, full_auto, "link", "Get archive")
            assert 'download, "big.bin", larger than 1.0 MB' in big
            assert sorted(path.name for path in downloads.iterdir()) == [
                "report (1).csv",
                "report.csv",
            ]
            assert _Site.big_sent < _BIG_CHUNKS * len(_CHUNK)
            with closing(connect_existing(fixture.settings.database_path)) as db:
                records = db.execute(
                    "SELECT id, name FROM run_artifacts WHERE run_id = ? ORDER BY name",
                    (full_auto.run_id,),
                ).fetchall()
            assert [name for _, name in records] == ["report (1).csv", "report.csv"]
            store = ArtifactStore(fixture.settings)
            for identifier, _ in records:
                artifact = store.open(full_auto.run_id, str(identifier))
                assert artifact is not None
                with open(artifact.fd, "rb") as file:
                    assert file.read() == _REPORT
        finally:
            await service.close()

    with _serve() as url:
        asyncio.run(run(url))


async def _decide_upload(fixture: PolicyFixture, other: Path) -> None:
    async with asyncio.timeout(5):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [approval] = pending
    assert approval.tool == "browser_upload"
    assert approval.category == "send"
    assert any(
        row.label == "Files" and row.value == f"{other} (17 bytes)" for row in approval.details
    )
    assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None


def test_the_file_chooser_takes_run_files_and_asks_for_any_other(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path, 1024 * 1024)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        other = tmp_path / "private" / "notes.txt"
        other.parent.mkdir()
        other.write_text("owner's own notes")
        try:
            ask_risky = fixture.run("ask_risky")
            page = tmp_path / "upload.html"
            page.write_text(_CHOOSER)
            await service.session()
            await service.view(ask_risky.run_id).navigate(page.as_uri())
            downloaded = await _click(tools, ask_risky, "link", "Get report")
            assert 'downloaded a file: "report.csv" (1.2 KB)' in downloaded
            assert "nothing chosen" in (await tools.look(ask_risky, {})).text
            opened = await _click(tools, ask_risky, "button", "Attachment")
            assert "opened a file chooser for one or more files" in opened
            # A file the run downloaded goes without asking.
            mine = await files.upload(ask_risky, {"files": ["report.csv"]})
            assert not mine.is_error, mine.text
            assert fixture.store.list(["pending", "allowed"], 10) == []
            assert "report.csv:1226" in (await tools.look(ask_risky, {})).text
            # Any other file is a send the owner approves, named in full on the card.
            again = await files.upload(ask_risky, {"files": [str(other)]})
            assert again.is_error and "No file chooser is open" in again.text
            await _click(tools, ask_risky, "button", "Attachment")
            asking = asyncio.create_task(files.upload(ask_risky, {"files": [str(other)]}))
            await _decide_upload(fixture, other)
            theirs = await asking
            assert not theirs.is_error, theirs.text
            assert "notes.txt:17" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_the_screenshot_is_a_png_of_the_run_tab(tmp_path: Path) -> None:
    async def run(url: str) -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path, 1024 * 1024)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        try:
            full_auto = fixture.run("full_auto")
            empty = await files.screenshot(full_auto, {})
            assert empty.is_error and empty.images == ()
            assert not (await tools.navigate(full_auto, {"url": url})).is_error
            shot = await files.screenshot(full_auto, {})
            assert not shot.is_error, shot.text
            [image] = shot.images
            assert image.mime_type == "image/png"
            assert image.data[:8] == b"\x89PNG\r\n\x1a\n"
            saved = tmp_path / "runs" / full_auto.run_id / "screenshots" / "screenshot-1.png"
            assert saved.read_bytes() == image.data
            assert "screenshot-1.png" in shot.text
        finally:
            await service.close()

    with _serve() as url:
        asyncio.run(run(url))
