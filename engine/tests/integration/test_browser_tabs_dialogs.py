"""Integration tests: clipboard, new tabs, dialogs and local pages on real Chromium (task 203).

Bundled Chromium, headless, on local file pages. The tools run through the
real classifier with the Full Auto gate, so a commit click is the one the
gate passed, exactly as in a run.
"""

import asyncio
import re
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.browser.driver import BrowserConfig, ChromeSession, Step, parse_snapshot_refs
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.browser.view import BrowserView
from support.gates import FullAutoGate

_RUN = RunContext("run-tabs", "full_auto", None, "fixture-chat", ConversationTaint(False))
_LONG = "This sentence is long enough to skip key-by-key typing in the driver."

_FORM = """<!doctype html><title>Form</title>
<label>Notes <textarea id="notes"></textarea></label>
<div id="pastes">0</div>
<script>
  document.addEventListener('paste', () => {
    const out = document.getElementById('pastes');
    out.textContent = String(Number(out.textContent) + 1);
  });
</script>"""
_OPENER = """<!doctype html><title>Opener</title>
<h1>Opener page</h1>
<a href="child.html" target="_blank" rel="noopener">Open details</a>"""
_CHILD = """<!doctype html><title>Child</title><h1>Details page</h1>"""
_SELF_OPENING = """<!doctype html><title>Ads</title><h1>Ad page</h1>
<script>window.open('child.html');</script>"""
_DIALOGS = """<!doctype html><title>Dialogs</title>
<button onclick="out.textContent = 'next ' + confirm('Delete everything?')">Next</button>
<button onclick="out.textContent = 'delete ' + confirm('Really delete?')">Delete item</button>
<div id="out">none</div>
<script>alert('Welcome to the dialogs page');</script>"""


def _config(tmp_path: Path) -> BrowserConfig:
    return BrowserConfig(
        profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs", channel=None, headless=True
    )


def _pages(tmp_path: Path) -> dict[str, str]:
    site = tmp_path / "site"
    site.mkdir()
    files = {
        "form": _FORM,
        "opener": _OPENER,
        "child": _CHILD,
        "ads": _SELF_OPENING,
        "dialogs": _DIALOGS,
    }
    urls: dict[str, str] = {}
    for name, html in files.items():
        path = site / f"{name}.html"
        path.write_text(html)
        urls[name] = path.as_uri()
    return urls


class _Router(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b"<!doctype html><title>Router</title><h1>Router admin</h1>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@contextmanager
def _router() -> Generator[str]:
    """A stand-in for a LAN admin page, on loopback."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Router)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def _ref(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}" \[ref=((?:f\d+)?e\d+)\]', view)
    assert match is not None, f"no {role} {name!r} in view:\n{view}"
    return match.group(1)


def test_long_text_is_inserted_without_the_clipboard(tmp_path: Path) -> None:
    async def run() -> None:
        urls = _pages(tmp_path)
        async with ChromeSession(_config(tmp_path)) as session:
            await session.navigate(_RUN.run_id, urls["form"])
            snapshot = await session.snapshot(_RUN.run_id)
            ref = next(
                ref
                for ref, element in parse_snapshot_refs(snapshot.text).items()
                if element.role == "textbox"
            )
            result = await session.act(_RUN.run_id, [Step(action="type", ref=ref, text=_LONG)])
            assert result.results[0].ok
            page = session.page_of(_RUN.run_id)
            assert page is not None
            assert await page.input_value("#notes") == _LONG
            # Nothing went through a paste, and no page may read the clipboard.
            assert await page.text_content("#pastes") == "0"
            for name in ("clipboard-read", "clipboard-write"):
                state = await page.evaluate(
                    "(name) => navigator.permissions.query({name}).then((s) => s.state)", name
                )
                assert state != "granted", name

    asyncio.run(run())


def test_a_tab_the_run_opens_becomes_its_tab_until_it_closes(tmp_path: Path) -> None:
    async def run() -> None:
        urls = _pages(tmp_path)
        async with ChromeSession(_config(tmp_path)) as session:
            view = BrowserView(session, _RUN.run_id, str)
            opened = await view.navigate(urls["opener"])
            link = _ref(opened, "link", "Open details")
            acted = await view.act([Step(action="click", ref=link)])
            assert "step 1 click: ok" in acted
            assert f"A new tab opened: {urls['child']}" in acted
            assert "Details page" in acted
            child = session.page_of(_RUN.run_id)
            assert child is not None and child.url == urls["child"]
            opener = child.context.pages
            assert any(page.url == urls["opener"] for page in opener)
            # The new tab closes by itself: the run is back on the opener.
            await child.close()
            back = await view.look()
            assert f"back on the previous tab: {urls['opener']}" in back
            assert "Opener page" in back
            # Run end closes every tab the run owned.
            await session.close_page(_RUN.run_id)
            assert all(page.is_closed() for page in opener)

    asyncio.run(run())


def test_a_tab_a_page_opens_by_itself_stays_in_the_background(tmp_path: Path) -> None:
    async def run() -> None:
        urls = _pages(tmp_path)
        async with ChromeSession(_config(tmp_path)) as session:
            view = BrowserView(session, _RUN.run_id, str)
            opened = await view.navigate(urls["ads"])
            page = session.page_of(_RUN.run_id)
            assert page is not None
            for _ in range(100):
                if len(page.context.pages) > 1:
                    break
                await asyncio.sleep(0.05)
            looked = await view.look()
            # Reported once, in whichever view came after the tab arrived.
            assert f"opened another tab by itself: {urls['child']}" in opened + looked
            assert "Ad page" in looked
            assert session.page_of(_RUN.run_id) is page
            others = [item for item in page.context.pages if item is not page]
            await session.close_page(_RUN.run_id)
            assert others and all(item.is_closed() for item in others)

    asyncio.run(run())


def test_dialogs_are_reported_and_only_a_commits_confirm_is_accepted(tmp_path: Path) -> None:
    async def run() -> None:
        urls = _pages(tmp_path)
        service = BrowserService(_config(tmp_path), None, HANDOFF_KEEP_SECONDS)
        tools = BrowserTools(service, FullAutoGate())
        try:
            await service.session()
            opened = await service.view(_RUN.run_id, str).navigate(urls["dialogs"])
            assert 'alert dialog: "Welcome to the dialogs page". Max dismissed it.' in opened
            looked = (await tools.look(_RUN, {})).text
            assert "Welcome" not in looked  # a notice is reported once
            # "Next" is not a commit: its confirm() is dismissed.
            plain = await tools.act(
                _RUN, {"steps": [{"action": "click", "ref": _ref(looked, "button", "Next")}]}
            )
            assert 'confirm dialog: "Delete everything?". Max dismissed it.' in plain.text
            assert "next false" in plain.text
            # "Delete item" is a delete commit the gate passed: its confirm() is accepted.
            commit = await tools.act(
                _RUN,
                {"steps": [{"action": "click", "ref": _ref(looked, "button", "Delete item")}]},
            )
            assert 'confirm dialog: "Really delete?". Max accepted it.' in commit.text
            assert "delete true" in commit.text
            # Dialog text is the page's own words: it stays inside the untrusted fence.
            fenced = commit.text.split("<web_content ", 1)[1]
            assert "Really delete?" in fenced
        finally:
            await service.close()

    asyncio.run(run())


def test_a_page_that_moves_to_the_local_network_is_not_read(tmp_path: Path) -> None:
    async def run(router: str) -> None:
        urls = _pages(tmp_path)
        async with ChromeSession(_config(tmp_path)) as session:
            view = BrowserView(session, _RUN.run_id, str)
            await view.navigate(urls["form"])
            page = session.page_of(_RUN.run_id)
            assert page is not None
            await page.evaluate(
                "(href) => { const a = document.createElement('a'); a.href = href; "
                "a.textContent = 'Router'; document.body.append(a); }",
                router,
            )
            looked = await view.look()
            acted = await view.act([Step(action="click", ref=_ref(looked, "link", "Router"))])
            assert "error [local_network]" in acted
            assert "browser_look" in acted
            assert "Router admin" not in acted
            # The refs of the withheld page are not issued; a look (through the
            # gate, as System settings) reads it.
            assert view.issued_url() == "about:blank"
            assert "Router admin" in await view.look()

    with _router() as router:
        asyncio.run(run(router))
