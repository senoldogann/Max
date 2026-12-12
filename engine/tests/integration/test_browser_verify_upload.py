"""Integration tests: step checks, uploads by ref, element screenshots and background tabs.

Task 327. Bundled Chromium, headless, against local fixture pages, with the
real approval gate, broker and policy store.
"""

import asyncio
import os
import re
import struct
import threading
from collections.abc import Awaitable, Callable, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.agent.tools.upload_plan import NamedFile
from maxd.agent.tools.upload_read import UploadFiles, read_payloads
from maxd.approvals.types import Approval
from maxd.browser.driver import BrowserConfig, BrowserDriverError
from maxd.browser.driver.read import open_background_page
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.policy_fixture import PolicyFixture

_FORM = """<!doctype html><title>Form</title>
<input aria-label="Email">
<select aria-label="Size"><option>Small</option><option>Large</option></select>
<button onclick="out.textContent = 'Saved'; document.title = 'Done'">Save</button>
<button onclick="setTimeout(() => location.href = 'other.html', 600)">Go later</button>
<p id="out">Unsaved</p>
<div style="width: 120px; height: 60px; background: teal" role="img" aria-label="Chart"></div>
<label>Attachment <input type="file" id="attachment" multiple
  onchange="chosen.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="chosen">nothing chosen</div>"""

_OTHER = """<!doctype html><title>Other</title>
<p id="out">The other page</p>"""

_TALL = """<!doctype html><title>Tall</title>
<div style="width: 120px; height: 5000px; background: teal" role="img" aria-label="Tall"></div>"""


def _ref(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}"[^\n]*?\[ref=((?:f\d+)?e\d+)\]', view)
    assert match is not None, f"no {role} {name!r} in view:\n{view}"
    return match.group(1)


def _service(tmp_path: Path) -> BrowserService:
    config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True)
    return BrowserService(config, None, HANDOFF_KEEP_SECONDS)


def _png_size(png: bytes) -> tuple[int, int]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    return width, height


async def _open(service: BrowserService, run: RunContext, page: Path) -> str:
    await service.session()
    return await service.view(run.run_id).navigate(page.as_uri())


def test_a_click_type_and_select_report_what_changed(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, page)
            email = _ref(view, "textbox", "Email")
            typed = await tools.act(
                full_auto, {"steps": [{"action": "type", "ref": email, "text": "a@b.test"}]}
            )
            assert not typed.is_error, typed.text
            assert "# step check since the last view:" in typed.text
            assert f'focus changed: none -> textbox "Email" [ref={email}]' in typed.text
            assert '+ textbox "Email": a@b.test' in typed.text
            size = _ref(view, "combobox", "Size")
            chosen = await tools.act(
                full_auto, {"steps": [{"action": "select", "ref": size, "option": "Large"}]}
            )
            assert "# step check since the last view:" in chosen.text
            assert f'combobox "Size" [ref={size}]' in chosen.text
            looked = (await tools.look(full_auto, {})).text
            clicked = await tools.act(
                full_auto, {"steps": [{"action": "click", "ref": _ref(looked, "button", "Save")}]}
            )
            assert "title changed: Form -> Done" in clicked.text
            assert "+ paragraph: Saved" in clicked.text
            assert "- paragraph: Unsaved" in clicked.text
            # The check is page text: it sits inside its own untrusted fence.
            fenced = re.search(r"<web_content [^>]*>\n# step check", clicked.text)
            assert fenced is not None
            # A scroll is not checked.
            scrolled = await tools.act(
                full_auto, {"steps": [{"action": "scroll", "scroll_x": 0, "scroll_y": 10}]}
            )
            assert "# step check" not in scrolled.text
        finally:
            await service.close()

    asyncio.run(run())


async def _wait_pending(fixture: PolicyFixture) -> Approval:
    async with asyncio.timeout(5):
        while not (pending := fixture.store.list(["pending"], 10)):
            await asyncio.sleep(0.01)
    [approval] = pending
    return approval


def test_an_upload_by_ref_asks_for_owner_downloads_and_refuses_hidden_data_and_links(
    tmp_path: Path,
) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        owner_downloads = tmp_path / "Downloads"
        owner_downloads.mkdir()
        (owner_downloads / "invoice.pdf").write_bytes(b"%PDF" + b"0" * 96)
        (owner_downloads / ".env").write_text("KEY=1")
        private = tmp_path / "Documents" / "taxes.pdf"
        private.parent.mkdir()
        private.write_text("private")
        (owner_downloads / "alias.pdf").symlink_to(private)
        data = tmp_path / "data"
        data.mkdir()
        (data / "maxd.sqlite3").write_text("db")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            attachment = _ref(view, "button", "Attachment")

            async def upload(path: str) -> str:
                result = await files.upload(ask_risky, {"files": [path], "ref": attachment})
                assert result.is_error, result.text
                return result.text

            assert "hidden" in await upload(str(owner_downloads / ".env"))
            assert "data folder" in await upload(str(data / "maxd.sqlite3"))
            # A link is judged by its target (task 327): the alias names a file in
            # ~/Documents, so it asks as a send, and the card shows the target.
            # A denied send sticks for the run, so the rest runs on a second run.
            asking_alias = asyncio.create_task(
                files.upload(ask_risky, {"files": ["~/Downloads/alias.pdf"], "ref": attachment})
            )
            alias_approval = await _wait_pending(fixture)
            assert alias_approval.category == "send"
            alias_rows = {row.label: row.value for row in alias_approval.details}
            assert alias_rows["Files"] == f"{private} (7 bytes)"
            assert (
                fixture.broker.decide(alias_approval.id, False, fixture.device_id, None) is not None
            )
            denied = await asking_alias
            assert denied.is_error and "did not approve" in denied.text
            assert (
                "Look again"
                in (
                    await files.upload(
                        ask_risky, {"files": ["~/Downloads/invoice.pdf"], "ref": "e999"}
                    )
                ).text
            )
            assert fixture.store.list(["pending", "allowed"], 10) == []
            # A file in the owner's Downloads is a send now (task 327): it asks,
            # and the card names its whole resolved path and its size.
            second = fixture.run("ask_risky")
            second_view = await _open(service, second, page)
            second_attachment = _ref(second_view, "button", "Attachment")
            asking = asyncio.create_task(
                files.upload(
                    second, {"files": ["~/Downloads/invoice.pdf"], "ref": second_attachment}
                )
            )
            approval = await _wait_pending(fixture)
            assert approval.tool == "browser_upload" and approval.category == "send"
            rows = {row.label: row.value for row in approval.details}
            assert rows["Files"] == f"{owner_downloads / 'invoice.pdf'} (100 bytes)"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert fixture.store.list(["pending"], 10) == []
            assert "invoice.pdf:100" in (await tools.look(second, {})).text
            # A ref that is not a file input is refused, with the way forward.
            looked = (await tools.look(second, {})).text
            wrong_task = asyncio.create_task(
                files.upload(
                    second,
                    {
                        "files": ["~/Downloads/invoice.pdf"],
                        "ref": _ref(looked, "button", "Save"),
                    },
                )
            )
            wrong_approval = await _wait_pending(fixture)
            assert (
                fixture.broker.decide(wrong_approval.id, True, fixture.device_id, None) is not None
            )
            wrong = await wrong_task
            assert wrong.is_error and "not a file input" in wrong.text
        finally:
            await service.close()

    asyncio.run(run())


def test_an_upload_from_elsewhere_still_asks_as_a_send(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            arguments: JsonObject = {
                "files": [str(notes)],
                "ref": _ref(view, "button", "Attachment"),
            }
            asking = asyncio.create_task(files.upload(ask_risky, arguments))
            approval = await _wait_pending(fixture)
            assert approval.tool == "browser_upload" and approval.category == "send"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert "notes.txt:17" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_an_upload_from_elsewhere_asks_in_full_auto_too(tmp_path: Path) -> None:
    """A file the run did not download itself always asks, Full Auto included (task 327)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, page)
            asking = asyncio.create_task(
                files.upload(
                    full_auto,
                    {"files": [str(notes)], "ref": _ref(view, "button", "Attachment")},
                )
            )
            approval = await _wait_pending(fixture)
            assert approval.tool == "browser_upload" and approval.category == "send"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert "notes.txt:17" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_screenshot_with_a_ref_is_cropped_to_the_element(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, page)
            whole = await files.screenshot(full_auto, {})
            assert _png_size(whole.images[0].data) == (1280, 800)
            chart = await files.screenshot(full_auto, {"ref": _ref(view, "img", "Chart")})
            assert not chart.is_error, chart.text
            assert _png_size(chart.images[0].data) == (120, 60)
            assert "screenshot-2.png" in chart.text
            stale = await files.screenshot(full_auto, {"ref": "e999"})
            assert stale.is_error and stale.images == ()
        finally:
            await service.close()

    asyncio.run(run())


def test_each_run_opens_its_own_tab_behind_the_current_one(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            first, second = fixture.run("full_auto"), fixture.run("full_auto")
            await _open(service, first, page)
            view = await _open(service, second, page)
            session = await service.session()
            one, two = session.page_of(first.run_id), session.page_of(second.run_id)
            assert one is not None and two is not None and one is not two
            # The second run's tab works without being brought to the front.
            clicked = await tools.act(
                second, {"steps": [{"action": "click", "ref": _ref(view, "button", "Save")}]}
            )
            assert "+ paragraph: Saved" in clicked.text
            await service.close_run(second.run_id)
            assert two.is_closed() and not one.is_closed()
        finally:
            await service.close()

    asyncio.run(run())


def test_a_delayed_navigation_reads_as_no_change_yet(tmp_path: Path) -> None:
    """The settle window ends before a setTimeout navigation starts (task 327): the step
    check says "no change yet" and tells the model to look again before submitting again."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        form = tmp_path / "form.html"
        form.write_text(_FORM)
        other = tmp_path / "other.html"
        other.write_text(_OTHER)
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, form)
            clicked = await tools.act(
                full_auto, {"steps": [{"action": "click", "ref": _ref(view, "button", "Go later")}]}
            )
            assert not clicked.is_error, clicked.text
            assert "visible text: no change yet" in clicked.text
            assert "look again before submitting again" in clicked.text
            async with asyncio.timeout(5):
                while "Other" not in (await tools.look(full_auto, {})).text:
                    await asyncio.sleep(0.05)
        finally:
            await service.close()

    asyncio.run(run())


def test_a_ref_upload_after_a_self_navigation_is_refused(tmp_path: Path) -> None:
    """The page navigates itself while the owner decides (task 327): the ref still
    resolves on the new page, but the upload is refused and nothing is sent."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        form = tmp_path / "form.html"
        form.write_text(_FORM)
        same = tmp_path / "same.html"
        same.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, form)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky,
                    {"files": [str(notes)], "ref": _ref(view, "button", "Attachment")},
                )
            )
            approval = await _wait_pending(fixture)
            assert approval.category == "send"
            session = await service.session()
            page = session.page_of(ask_risky.run_id)
            assert page is not None
            await page.evaluate(f"location.href = '{same.as_uri()}'")
            await page.wait_for_url(same.as_uri(), timeout=5000)
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            refused = await asking
            assert refused.is_error and "changed while waiting" in refused.text
            assert "nothing chosen" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


class _OuterSite(BaseHTTPRequestHandler):
    inner_port = 0

    def do_GET(self) -> None:
        if self.path == "/blank.html":
            body = (
                b"<!doctype html><title>Blank outer</title><iframe id=f></iframe>"
                b"<script>const d=document.getElementById('f').contentDocument;"
                b"d.body.innerHTML='<label>Attachment <input type=file multiple "
                b'onchange="chosen.textContent=[...this.files].map(f=>f.name).join()">'
                b"</label><div id=chosen>nothing chosen</div>';</script>"
            )
        else:
            body = (
                "<!doctype html><title>Outer</title>"
                f'<iframe src="http://localhost:{type(self).inner_port}/inner.html" '
                'style="width:600px;height:400px"></iframe>'
            ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


class _InnerSite(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = (
            b"<!doctype html><title>Inner</title>"
            b'<label>Attachment <input type="file" id="attachment" multiple '
            b'onchange="chosen.textContent = [...this.files].map((f) => '
            b"f.name + ':' + f.size).join(',')\">"
            b'</label><div id="chosen">nothing chosen</div>'
        )
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


def test_a_cross_origin_iframe_input_shows_the_iframe_origin(tmp_path: Path) -> None:
    """The card names the frame holding the input (task 327): the iframe is on localhost,
    the top page on 127.0.0.1, and the Site row is the iframe's origin."""

    async def run() -> None:
        inner_server = ThreadingHTTPServer(("127.0.0.1", 0), _InnerSite)
        threading.Thread(target=inner_server.serve_forever, daemon=True).start()
        _OuterSite.inner_port = inner_server.server_address[1]
        outer_server = ThreadingHTTPServer(("127.0.0.1", 0), _OuterSite)
        threading.Thread(target=outer_server.serve_forever, daemon=True).start()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = _service(tmp_path)
            files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
            notes = tmp_path / "Documents" / "notes.txt"
            notes.parent.mkdir()
            notes.write_text("owner's own notes")
            outer_url = f"http://127.0.0.1:{outer_server.server_address[1]}/"
            try:
                ask_risky = fixture.run("ask_risky")
                await service.session()
                await service.view(ask_risky.run_id).navigate(outer_url)
                # The view, not the gated look: a 127.0.0.1 page is local-network,
                # so the gated look would ask instead of reading.
                async with asyncio.timeout(5):
                    while "Attachment" not in (view := await service.view(ask_risky.run_id).look()):
                        await asyncio.sleep(0.05)
                asking = asyncio.create_task(
                    files.upload(
                        ask_risky,
                        {"files": [str(notes)], "ref": _ref(view, "button", "Attachment")},
                    )
                )
                approval = await _wait_pending(fixture)
                assert approval.category == "send"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == f"http://localhost:{_OuterSite.inner_port}"
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                sent = await asking
                assert not sent.is_error, sent.text
                assert "notes.txt:17" in await service.view(ask_risky.run_id).look()
            finally:
                await service.close()
        finally:
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_file_over_the_upload_cap_is_refused_naming_the_limit(tmp_path: Path) -> None:
    """Files are read into memory under one named 48 MB total cap (task 327)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        full_auto = fixture.run("full_auto")
        downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
        downloads.mkdir(parents=True)
        (downloads / "big.bin").write_bytes(b"x" * (51 * 1024 * 1024))
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            view = await _open(service, full_auto, page)
            refused = await files.upload(
                full_auto, {"files": ["big.bin"], "ref": _ref(view, "button", "Attachment")}
            )
            assert refused.is_error and "together are larger than 48.0 MB" in refused.text
            assert "nothing chosen" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_tall_element_screenshot_is_clipped_to_the_viewport(tmp_path: Path) -> None:
    """A 5000 px tall element is shot as its visible part only (task 327)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "tall.html"
        page.write_text(_TALL)
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, page)
            shot = await files.screenshot(full_auto, {"ref": _ref(view, "img", "Tall")})
            assert not shot.is_error, shot.text
            assert _png_size(shot.images[0].data) == (120, 800)
        finally:
            await service.close()

    asyncio.run(run())


type _CdpSend = Callable[[str, JsonObject], Awaitable[JsonObject]]


async def _chrome_targets(browser: Browser) -> set[str]:
    session = await browser.new_browser_cdp_session()
    try:
        result = await cast(_CdpSend, session.send)("Target.getTargets", {})
        infos = result.get("targetInfos")
        if not isinstance(infos, list):
            return set()
        targets: set[str] = set()
        for info in infos:
            if isinstance(info, dict):
                target_id = info.get("targetId")
                if isinstance(target_id, str):
                    targets.add(target_id)
        return targets
    finally:
        await session.detach()


def test_a_timed_out_background_open_closes_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A background open that times out leaves no tab behind (task 327)."""
    import maxd.browser.driver.read as read_mod

    original = read_mod._target_id  # pyright: ignore[reportPrivateUsage]

    async def slow_target_id(context: BrowserContext, page: Page) -> str:
        await asyncio.sleep(1)
        return await original(context, page)

    monkeypatch.setattr(read_mod, "_target_id", slow_target_id)

    async def run() -> None:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context()
            try:
                before = await _chrome_targets(browser)
                with pytest.raises(BrowserDriverError):
                    await open_background_page(context, 50)
                loop = asyncio.get_running_loop()
                deadline = loop.time() + 5
                while await _chrome_targets(browser) != before and loop.time() < deadline:
                    await asyncio.sleep(0.02)
                assert await _chrome_targets(browser) == before
            finally:
                await browser.close()

    asyncio.run(run())


def _serve_pair() -> tuple[ThreadingHTTPServer, ThreadingHTTPServer, str]:
    inner_server = ThreadingHTTPServer(("127.0.0.1", 0), _InnerSite)
    threading.Thread(target=inner_server.serve_forever, daemon=True).start()
    _OuterSite.inner_port = inner_server.server_address[1]
    outer_server = ThreadingHTTPServer(("127.0.0.1", 0), _OuterSite)
    threading.Thread(target=outer_server.serve_forever, daemon=True).start()
    return inner_server, outer_server, f"http://127.0.0.1:{outer_server.server_address[1]}"


async def _wait_attachment(service: BrowserService, run: RunContext) -> str:
    async with asyncio.timeout(10):
        while "Attachment" not in (view := await service.view(run.run_id).look()):
            await asyncio.sleep(0.05)
    return view


def test_a_chooser_from_a_cross_origin_iframe_names_the_iframe(tmp_path: Path) -> None:
    """The bug (task 327 review): a chooser card named the top page, but a
    cross-origin iframe's input opens the same chooser and the iframe
    receives the file. The card names the iframe's origin, and the iframe
    navigating while the owner decides refuses the upload."""

    async def run() -> None:
        inner_server, outer_server, outer_url = _serve_pair()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = _service(tmp_path)
            tools = BrowserTools(service, fixture.gate)
            files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
            notes = tmp_path / "Documents" / "notes.txt"
            notes.parent.mkdir()
            notes.write_text("owner's own notes")
            try:
                full_auto = fixture.run("full_auto")
                await service.session()
                await service.view(full_auto.run_id).navigate(outer_url + "/")
                view = await _wait_attachment(service, full_auto)
                opened = await tools.act(
                    full_auto,
                    {"steps": [{"action": "click", "ref": _ref(view, "button", "Attachment")}]},
                )
                assert not opened.is_error, opened.text
                asking = asyncio.create_task(files.upload(full_auto, {"files": [str(notes)]}))
                approval = await _wait_pending(fixture)
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == f"http://localhost:{_OuterSite.inner_port}"
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                sent = await asking
                assert not sent.is_error, sent.text
                assert "notes.txt:17" in await service.view(full_auto.run_id).look()
                # Again, but the iframe navigates while the owner decides.
                view = await _wait_attachment(service, full_auto)
                opened = await tools.act(
                    full_auto,
                    {"steps": [{"action": "click", "ref": _ref(view, "button", "Attachment")}]},
                )
                assert not opened.is_error, opened.text
                asking = asyncio.create_task(files.upload(full_auto, {"files": [str(notes)]}))
                approval = await _wait_pending(fixture)
                session = await service.session()
                page = session.page_of(full_auto.run_id)
                assert page is not None
                await page.evaluate(
                    f"document.querySelector('iframe').src = "
                    f"'http://localhost:{_OuterSite.inner_port}/other.html'"
                )
                async with asyncio.timeout(10):
                    while not any(frame.url.endswith("/other.html") for frame in page.frames):
                        await asyncio.sleep(0.05)
                await _wait_attachment(service, full_auto)
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                refused = await asking
                assert refused.is_error and "changed while waiting" in refused.text
                assert "nothing chosen" in await service.view(full_auto.run_id).look()
            finally:
                await service.close()
        finally:
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_an_opaque_origin_frame_is_refused_before_the_gate(tmp_path: Path) -> None:
    """A sandboxed frame has no site of its own (task 327 review): its
    origin is opaque, so there is nothing truthful to put on the card and
    the upload is refused before the owner is asked."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "sandboxed.html"
        page.write_text(
            "<!doctype html><title>Outer</title>"
            '<iframe sandbox="allow-scripts" srcdoc="'
            "<label>Attachment <input type=file></label>"
            '"></iframe>'
        )
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            view = await _wait_attachment(service, ask_risky)
            refused = await files.upload(
                ask_risky, {"files": [str(notes)], "ref": _ref(view, "button", "Attachment")}
            )
            assert refused.is_error and "no site of its own" in refused.text
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    asyncio.run(run())


def test_an_about_blank_iframe_shows_its_parents_origin(tmp_path: Path) -> None:
    """An about:blank iframe reports its parent's origin (task 327
    review), and that origin is the one on the card."""

    async def run() -> None:
        inner_server, outer_server, outer_url = _serve_pair()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = _service(tmp_path)
            files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
            notes = tmp_path / "Documents" / "notes.txt"
            notes.parent.mkdir()
            notes.write_text("owner's own notes")
            try:
                full_auto = fixture.run("full_auto")
                await service.session()
                await service.view(full_auto.run_id).navigate(outer_url + "/blank.html")
                view = await _wait_attachment(service, full_auto)
                asking = asyncio.create_task(
                    files.upload(
                        full_auto,
                        {"files": [str(notes)], "ref": _ref(view, "button", "Attachment")},
                    )
                )
                approval = await _wait_pending(fixture)
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == outer_url
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                sent = await asking
                assert not sent.is_error, sent.text
                assert "notes.txt" in await service.view(full_auto.run_id).look()
            finally:
                await service.close()
        finally:
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_name_the_card_cannot_show_exactly_is_refused(tmp_path: Path) -> None:
    """The bug (task 327 review): the card cleans labels, so a double
    space or a tab in a path was approved spelled differently from the
    file sent. Such a name is refused before the gate."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        folder = tmp_path / "Documents"
        folder.mkdir()
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            attachment = _ref(view, "button", "Attachment")
            for name in ("two  spaces.txt", "tab\tname.txt"):
                odd = folder / name
                odd.write_text("odd")
                refused = await files.upload(ask_risky, {"files": [str(odd)], "ref": attachment})
                assert refused.is_error and "cannot show" in refused.text
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    asyncio.run(run())


def test_a_fifo_upload_is_refused_without_asking(tmp_path: Path) -> None:
    """The bug (task 327 review): naming a FIFO froze the engine on an
    open that waits for a writer. It is refused at once, before the gate."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        fifo = tmp_path / "Documents" / "pipe"
        fifo.parent.mkdir()
        os.mkfifo(fifo)
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            refused = await asyncio.wait_for(
                files.upload(
                    ask_risky,
                    {"files": [str(fifo)], "ref": _ref(view, "button", "Attachment")},
                ),
                10,
            )
            assert refused.is_error and "no file" in refused.text
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    asyncio.run(run())


def test_a_held_read_refuses_the_upload_and_uploads_nothing(tmp_path: Path) -> None:
    """The bug (task 327 review): the read ran on the event loop, where a
    macOS privacy dialog could freeze the engine. A held reader times
    out, the refusal names the likely dialog, and nothing is uploaded."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        held = threading.Event()
        started = threading.Event()

        def held_read(files: Sequence[NamedFile], cap: int) -> str:
            started.set()
            held.wait(60)
            return "read finished"

        adapter = UploadFiles(tmp_path, tmp_path / "data", 1024, 5.0, 0.05, held_read)
        files = BrowserFileTools(service, fixture.gate, adapter)
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky,
                    {"files": [str(notes)], "ref": _ref(view, "button", "Attachment")},
                )
            )
            approval = await _wait_pending(fixture)
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            async with asyncio.timeout(10):
                while not started.is_set():
                    await asyncio.sleep(0.001)
            # The loop keeps serving another coroutine while the read is held.
            served = asyncio.Event()
            asyncio.get_running_loop().call_soon(served.set)
            await asyncio.wait_for(served.wait(), 10)
            refused = await asyncio.wait_for(asking, 10)
            assert refused.is_error and "could not read the file in time" in refused.text
            assert "allow access on the Mac" in refused.text
            held.set()
            assert "nothing chosen" in (await tools.look(ask_risky, {})).text
        finally:
            held.set()
            await service.close()

    asyncio.run(run())


def test_two_files_over_the_total_cap_are_refused_together(tmp_path: Path) -> None:
    """The cap is on the call's total (task 327 review), judged before the
    gate from the planned sizes: two small downloads over a small cap
    passed in by the test are refused naming the limit."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        adapter = UploadFiles(
            tmp_path,
            tmp_path / "data",
            10,
            5.0,
            30.0,
            read_payloads,
        )
        files = BrowserFileTools(service, fixture.gate, adapter)
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            full_auto = fixture.run("full_auto")
            downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
            downloads.mkdir(parents=True)
            (downloads / "one.bin").write_bytes(b"x" * 6)
            (downloads / "two.bin").write_bytes(b"y" * 6)
            view = await _open(service, full_auto, page)
            refused = await files.upload(
                full_auto,
                {"files": ["one.bin", "two.bin"], "ref": _ref(view, "button", "Attachment")},
            )
            assert refused.is_error and "together are larger than 10 bytes" in refused.text
            assert fixture.store.list(["pending"], 10) == []
            assert "nothing chosen" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_an_element_screenshot_ignores_a_redefined_viewport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 review): with no Playwright viewport (headed
    Chrome, simulated here) the clip size came from window.innerWidth in
    the page's own world, which the page can redefine. CDP layout metrics
    give the tab's real size."""
    monkeypatch.setattr(Page, "viewport_size", property(lambda self: None))

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "tall.html"
        page.write_text(
            "<!doctype html><title>Tall</title><script>"
            "Object.defineProperty(window, 'innerWidth', {get: () => 10});"
            "Object.defineProperty(window, 'innerHeight', {get: () => 10});"
            "</script>"
            '<div style="width: 120px; height: 5000px; background: teal" '
            'role="img" aria-label="Tall"></div>'
        )
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, page)
            shot = await files.screenshot(full_auto, {"ref": _ref(view, "img", "Tall")})
            assert not shot.is_error, shot.text
            assert _png_size(shot.images[0].data) == (120, 800)
        finally:
            await service.close()

    asyncio.run(run())
