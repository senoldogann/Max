"""Integration tests: uploads from iframes name the frame's origin (task 327).

Bundled Chromium, headless, against local fixture pages and local HTTP
servers, with the real approval gate, broker and policy store. Split
from test_browser_verify_upload.py by topic; shared helpers live in
support.browser_verify."""

import asyncio
import threading
from collections.abc import Sequence
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.async_api import FilePayload

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.agent.tools.upload_plan import NamedFile
from maxd.agent.tools.upload_read import UploadFiles, read_payloads
from maxd.browser.service import BrowserService
from support.browser_verify import (
    InnerSite,
    OuterSite,
    make_service,
    open_page,
    ref,
    serve_pair,
    wait_attachment,
    wait_pending,
)
from support.policy_fixture import PolicyFixture


def _notes(tmp_path: Path) -> Path:
    notes = tmp_path / "Documents" / "notes.txt"
    notes.parent.mkdir()
    notes.write_text("owner's own notes")
    return notes


async def _refused_before_gate(
    files: BrowserFileTools, fixture: PolicyFixture, run: RunContext, arguments: JsonObject
) -> ToolResult:
    """An upload that must be refused before the owner is asked; if a card
    appears instead, deny it and fail naming the Site row it showed."""
    asking = asyncio.create_task(files.upload(run, arguments))
    async with asyncio.timeout(10):
        while not asking.done() and not fixture.store.list(["pending"], 10):
            await asyncio.sleep(0.01)
    pending = fixture.store.list(["pending"], 10)
    if pending:
        rows = {row.label: row.value for row in pending[0].details}
        assert fixture.broker.decide(pending[0].id, False, fixture.device_id, None) is not None
        await asking
        raise AssertionError(f"upload reached the gate with Site={rows.get('Site')!r}")
    return await asking


async def _navigate_iframe(service: BrowserService, run: RunContext, url: str, marker: str) -> None:
    session = await service.session()
    page = session.page_of(run.run_id)
    assert page is not None
    await page.evaluate(f"document.querySelector('iframe').src = '{url}'")
    async with asyncio.timeout(10):
        while not any(frame.url.endswith(marker) for frame in page.frames):
            await asyncio.sleep(0.05)
    await wait_attachment(service, run)


def test_a_cross_origin_iframe_input_shows_the_iframe_origin(tmp_path: Path) -> None:
    """The card names the frame holding the input (task 327): the iframe is on localhost,
    the top page on 127.0.0.1, and the Site row is the iframe's origin."""

    async def run() -> None:
        inner_server = ThreadingHTTPServer(("127.0.0.1", 0), InnerSite)
        threading.Thread(target=inner_server.serve_forever, daemon=True).start()
        OuterSite.inner_port = inner_server.server_address[1]
        outer_server = ThreadingHTTPServer(("127.0.0.1", 0), OuterSite)
        threading.Thread(target=outer_server.serve_forever, daemon=True).start()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = make_service(tmp_path)
            files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
            notes = _notes(tmp_path)
            outer_url = f"http://127.0.0.1:{outer_server.server_address[1]}/"
            try:
                ask_risky = fixture.run("ask_risky")
                await service.session()
                await service.view(ask_risky.run_id, str).navigate(outer_url)
                # The view, not the gated look: a 127.0.0.1 page is local-network,
                # so the gated look would ask instead of reading.
                async with asyncio.timeout(5):
                    while "Attachment" not in (
                        view := await service.view(ask_risky.run_id, str).look()
                    ):
                        await asyncio.sleep(0.05)
                asking = asyncio.create_task(
                    files.upload(
                        ask_risky,
                        {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                    )
                )
                approval = await wait_pending(fixture)
                assert approval.category == "send"
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == f"http://localhost:{OuterSite.inner_port}"
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                sent = await asking
                assert not sent.is_error, sent.text
                assert "notes.txt:17" in await service.view(ask_risky.run_id, str).look()
            finally:
                await service.close()
        finally:
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_chooser_from_a_cross_origin_iframe_names_the_iframe(tmp_path: Path) -> None:
    """The bug (task 327 review): a chooser card named the top page, but a
    cross-origin iframe's input opens the same chooser and the iframe
    receives the file. The card names the iframe's origin, and the iframe
    navigating while the owner decides refuses the upload."""

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = make_service(tmp_path)
            tools = BrowserTools(service, fixture.gate)
            files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
            notes = _notes(tmp_path)
            try:
                full_auto = fixture.run("full_auto")
                await service.session()
                await service.view(full_auto.run_id, str).navigate(outer_url + "/")
                view = await wait_attachment(service, full_auto)
                opened = await tools.act(
                    full_auto,
                    {"steps": [{"action": "click", "ref": ref(view, "button", "Attachment")}]},
                )
                assert not opened.is_error, opened.text
                asking = asyncio.create_task(files.upload(full_auto, {"files": [str(notes)]}))
                approval = await wait_pending(fixture)
                rows = {row.label: row.value for row in approval.details}
                assert rows["Site"] == f"http://localhost:{OuterSite.inner_port}"
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                sent = await asking
                assert not sent.is_error, sent.text
                assert "notes.txt:17" in await service.view(full_auto.run_id, str).look()
                # Again, but the iframe navigates while the owner decides.
                view = await wait_attachment(service, full_auto)
                opened = await tools.act(
                    full_auto,
                    {"steps": [{"action": "click", "ref": ref(view, "button", "Attachment")}]},
                )
                assert not opened.is_error, opened.text
                asking = asyncio.create_task(files.upload(full_auto, {"files": [str(notes)]}))
                approval = await wait_pending(fixture)
                await _navigate_iframe(
                    service,
                    full_auto,
                    f"http://localhost:{OuterSite.inner_port}/other.html",
                    "/other.html",
                )
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                refused = await asking
                assert refused.is_error and "changed while waiting" in refused.text
                assert "nothing chosen" in await service.view(full_auto.run_id, str).look()
            finally:
                await service.close()
        finally:
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_srcdoc_frame_is_refused_before_the_gate(tmp_path: Path) -> None:
    """A srcdoc frame has no site of its own (task 327 review): its URL
    is about:srcdoc, so there is nothing truthful to put on the card and
    the upload is refused before the owner is asked. A sandboxed http(s)
    frame is different: it keeps its true site (round 5 test)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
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
            view = await open_page(service, ask_risky, page)
            view = await wait_attachment(service, ask_risky)
            refused = await files.upload(
                ask_risky, {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
            )
            assert refused.is_error and "no site of its own" in refused.text
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    asyncio.run(run())


def test_an_about_blank_iframe_is_refused_before_the_gate(tmp_path: Path) -> None:
    """An about:blank iframe has no site of its own (task 327 round 4):
    no page script decides the Site row, so uploads into about:blank
    frames are refused before the owner is asked."""

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = make_service(tmp_path)
            files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
            notes = _notes(tmp_path)
            try:
                full_auto = fixture.run("full_auto")
                await service.session()
                await service.view(full_auto.run_id, str).navigate(outer_url + "/blank.html")
                view = await wait_attachment(service, full_auto)
                refused = await _refused_before_gate(
                    files,
                    fixture,
                    full_auto,
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                )
                assert refused.is_error and "no site of its own" in refused.text
            finally:
                await service.close()
        finally:
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_sandboxed_frame_cannot_spoof_the_site_row(tmp_path: Path) -> None:
    """The blocker (task 327 round 4, proved on the Mac): the Site row was
    read with window.origin in the page's own JavaScript world, so a
    sandboxed srcdoc frame running window.origin = 'https://bank.example'
    put that on the card and received the file after approval. The frame
    now comes from Playwright, its URL is about:srcdoc, and the upload is
    refused before the gate."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = _notes(tmp_path)
        page = tmp_path / "spoof.html"
        page.write_text(
            "<!doctype html><title>Outer</title>"
            '<iframe sandbox="allow-scripts" srcdoc="'
            "<script>window.origin = 'https://bank.example'</script>"
            "<label>Attachment <input type=file></label>"
            '"></iframe>'
        )
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, page)
            view = await wait_attachment(service, ask_risky)
            refused = await _refused_before_gate(
                files,
                fixture,
                ask_risky,
                {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
            )
            assert refused.is_error and "no site of its own" in refused.text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_file_page_cannot_spoof_the_site_row(tmp_path: Path) -> None:
    """The blocker (task 327 round 4, proved on the Mac): a file:// top
    page redefining window.origin put https://bank.example on the card.
    The origin is now computed in Python from the frame's URL, so the
    card shows file:// and the file goes only after that approval."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = _notes(tmp_path)
        page = tmp_path / "spoof.html"
        page.write_text(
            "<!doctype html><title>Spoof</title>"
            "<script>Object.defineProperty(window, 'origin', "
            "{get: () => 'https://bank.example'})</script>"
            '<label>Attachment <input type="file" '
            'onchange="chosen.textContent = this.files[0].name"></label>'
            '<div id="chosen">nothing chosen</div>'
        )
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, page)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky, {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
                )
            )
            approval = await wait_pending(fixture)
            rows = {row.label: row.value for row in approval.details}
            assert rows["Site"] == "file://", rows
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert "notes.txt" in await service.view(ask_risky.run_id, str).look()
        finally:
            await service.close()

    asyncio.run(run())


def test_a_frame_that_changes_during_a_held_read_is_refused(tmp_path: Path) -> None:
    """The bug (task 327 round 4): the frame was rechecked before the
    re-plan and the read, so it could be 35 s stale at the upload. The
    read now happens first and the recheck immediately before the
    upload, so an iframe that navigates during a held read refuses."""

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = make_service(tmp_path)
            held = threading.Event()
            started = threading.Event()

            def held_read(files: Sequence[NamedFile], cap: int) -> list[FilePayload] | str:
                started.set()
                held.wait(60)
                return read_payloads(files, cap)

            adapter = UploadFiles(tmp_path, tmp_path / "data", 1024, 5.0, 30.0, held_read)
            files = BrowserFileTools(service, fixture.gate, adapter)
            notes = _notes(tmp_path)
            try:
                full_auto = fixture.run("full_auto")
                await service.session()
                await service.view(full_auto.run_id, str).navigate(outer_url + "/")
                view = await wait_attachment(service, full_auto)
                asking = asyncio.create_task(
                    files.upload(
                        full_auto,
                        {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                    )
                )
                approval = await wait_pending(fixture)
                assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
                async with asyncio.timeout(10):
                    while not started.is_set():
                        await asyncio.sleep(0.001)
                await _navigate_iframe(
                    service,
                    full_auto,
                    f"http://localhost:{OuterSite.inner_port}/inner.html?again=1",
                    "again=1",
                )
                held.set()
                refused = await asyncio.wait_for(asking, 10)
                assert refused.is_error and "changed while waiting" in refused.text, refused.text
                assert "nothing chosen" in await service.view(full_auto.run_id, str).look()
            finally:
                held.set()
                await service.close()
        finally:
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())
