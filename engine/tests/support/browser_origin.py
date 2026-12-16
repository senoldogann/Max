"""Two loopback sites for the task 398 upload-origin tests.

The same pages on two ports, so two origins: site A serves the
statement (directly, by redirect, and in a cross-origin iframe's
``blob:`` and ``data:`` links) whichever site's page the run is on.
Site A's opener page also opens a popup on site B's plain page and,
once that page says it is ready, navigates the popup to a ``data:``
download: the file is A's doing while the popup still shows B.
Shared by ``test_browser_upload_origin.py`` and
``test_browser_upload_provenance.py``, split out so each topic file
stays under the 400-line limit.
"""

import asyncio
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import ToolResult
from maxd.browser.service import BrowserService
from support.browser_verify import ref

STATEMENT = b"day,steps\n2026-12-11,9000\n"
_PAGE = """<!doctype html><title>Files</title>
<a href="{statement_origin}/statement.csv">Get statement</a>
<a href="/note.csv">Get note</a>
<a href="/redirect.csv">Get redirected</a>
<iframe src="{statement_origin}/frame.html"></iframe>
<label>Attachment <input type="file" id="attachment" multiple
  onchange="chosen.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="chosen">nothing chosen</div>"""
#: Site A's frame, embedded by both sites: on site B's page it is a
#: cross-origin iframe whose blob: and data: downloads site B's page
#: must not be credited with.
_FRAME = """<!doctype html><title>Frame</title>
<a id="blob" download="blob.csv">Get blob</a>
<a href="data:text/csv,day%2Csteps" download="data.csv">Get data</a>
<script>blob.href = URL.createObjectURL(new Blob(["day,steps"], {type: "text/csv"}))</script>"""
#: Site B's plain page, the popup's landing page: no frame of another
#: origin, so at the download the popup is site B through and
#: through. Once its DOM is loaded it tells its opener it is ready, which
#: is the opener's cue to navigate it to the ``data:`` download; a
#: message posted earlier lands while the popup's own navigation is
#: unfinished, and the test waits out the full navigation timeout.
_PLAIN = """<!doctype html><title>Plain</title>
<label>Attachment <input type="file" id="attachment" multiple
  onchange="chosen.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="chosen">nothing chosen</div>
<script>document.addEventListener("DOMContentLoaded", () => {
  if (opener) opener.postMessage("ready", "*")
})</script>"""
#: Site A's opener page: the click opens the popup on site B, and
#: site B's ready message makes this page -- site A -- navigate the
#: popup to a ``data:`` download. ``__POPUP_ORIGIN__`` is site B.
_OPENER = """<!doctype html><title>Opener</title>
<a href="#" id="open">Open popup</a>
<script>
let popup;
addEventListener("message", (event) => {
  if (event.origin === "__POPUP_ORIGIN__" && event.data === "ready" && popup) {
    popup.location = "data:application/octet-stream,day%2Csteps";
  }
});
document.getElementById("open").onclick = () => {
  popup = window.open("__POPUP_ORIGIN__/plain.html");
  return false;
};
</script>"""


class _Site(BaseHTTPRequestHandler):
    #: Both sites' Get statement link points here: site A serves the
    #: file whichever site's page the run clicked it on.
    statement_origin = ""
    #: The opener page's popup lands here: site B.
    popup_origin = ""

    def do_GET(self) -> None:
        if self.path == "/redirect.csv":
            # Whichever site's page linked here, site A serves the file.
            self.send_response(302)
            self.send_header("Location", type(self).statement_origin + "/statement.csv")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path == "/statement.csv":
            body, kind, disposition = STATEMENT, "text/csv", 'attachment; filename="statement.csv"'
        elif self.path == "/note.csv":
            body, kind, disposition = b"note\n", "text/csv", 'attachment; filename="note.csv"'
        elif self.path == "/frame.html":
            body, kind, disposition = _FRAME.encode(), "text/html", None
        elif self.path == "/plain.html":
            body, kind, disposition = _PLAIN.encode(), "text/html", None
        elif self.path == "/opener.html":
            opener = _OPENER.replace("__POPUP_ORIGIN__", type(self).popup_origin)
            body, kind, disposition = opener.encode(), "text/html", None
        else:
            page = _PAGE.format(statement_origin=type(self).statement_origin)
            body, kind, disposition = page.encode(), "text/html", None
        self.send_response(200)
        self.send_header("Content-Type", kind)
        if disposition is not None:
            self.send_header("Content-Disposition", disposition)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def serve_pair() -> Generator[tuple[str, str]]:
    """Two sites: the same pages on two ports, so two origins."""
    servers = [ThreadingHTTPServer(("127.0.0.1", 0), _Site) for _ in range(2)]
    _Site.statement_origin = f"http://127.0.0.1:{servers[0].server_address[1]}"
    _Site.popup_origin = f"http://127.0.0.1:{servers[1].server_address[1]}"
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield (
            f"http://127.0.0.1:{servers[0].server_address[1]}",
            f"http://127.0.0.1:{servers[1].server_address[1]}",
        )
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()


async def open_attachment(tools: BrowserTools, run: RunContext, origin: str) -> str:
    """Navigate to ``origin`` and return the Attachment input's ref."""
    navigated = await tools.navigate(run, {"url": origin + "/"})
    assert not navigated.is_error, navigated.text
    looked = await tools.look(run, {})
    assert not looked.is_error, looked.text
    return ref(looked.text, "button", "Attachment")


async def download_statement(tools: BrowserTools, run: RunContext, origin: str) -> None:
    navigated = await tools.navigate(run, {"url": origin + "/"})
    assert not navigated.is_error, navigated.text
    looked = await tools.look(run, {})
    assert not looked.is_error, looked.text
    acted = await tools.act(
        run, {"steps": [{"action": "click", "ref": ref(looked.text, "link", "Get statement")}]}
    )
    assert not acted.is_error, acted.text
    assert 'downloaded a file: "statement.csv"' in acted.text, acted.text


async def chosen(service: BrowserService, run: RunContext) -> str:
    """What the page's input holds, read without a look (a look would
    move the view epoch the pending upload's recheck compares)."""
    page = (await service.session()).page_of(run.run_id)
    assert page is not None
    chosen = await page.evaluate("document.getElementById('chosen').textContent")
    assert isinstance(chosen, str)
    return chosen


async def start_upload(
    files: BrowserFileTools,
    tools: BrowserTools,
    run: RunContext,
    origin: str,
    name: str = "statement.csv",
) -> asyncio.Task[ToolResult]:
    attachment = await open_attachment(tools, run, origin)
    return asyncio.create_task(files.upload(run, {"files": [name], "ref": attachment}))
