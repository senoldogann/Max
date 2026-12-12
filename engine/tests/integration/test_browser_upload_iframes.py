"""Integration tests: uploads from iframes name the frame's origin (task 327).

Bundled Chromium, headless, against local fixture pages and local HTTP
servers, with the real approval gate, broker and policy store. Split
from test_browser_verify_upload.py by topic; shared helpers live in
support.browser_verify."""

import asyncio
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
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
                assert "notes.txt:17" in await service.view(ask_risky.run_id).look()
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
            notes = tmp_path / "Documents" / "notes.txt"
            notes.parent.mkdir()
            notes.write_text("owner's own notes")
            try:
                full_auto = fixture.run("full_auto")
                await service.session()
                await service.view(full_auto.run_id).navigate(outer_url + "/")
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
                assert "notes.txt:17" in await service.view(full_auto.run_id).look()
                # Again, but the iframe navigates while the owner decides.
                view = await wait_attachment(service, full_auto)
                opened = await tools.act(
                    full_auto,
                    {"steps": [{"action": "click", "ref": ref(view, "button", "Attachment")}]},
                )
                assert not opened.is_error, opened.text
                asking = asyncio.create_task(files.upload(full_auto, {"files": [str(notes)]}))
                approval = await wait_pending(fixture)
                session = await service.session()
                page = session.page_of(full_auto.run_id)
                assert page is not None
                await page.evaluate(
                    f"document.querySelector('iframe').src = "
                    f"'http://localhost:{OuterSite.inner_port}/other.html'"
                )
                async with asyncio.timeout(10):
                    while not any(frame.url.endswith("/other.html") for frame in page.frames):
                        await asyncio.sleep(0.05)
                await wait_attachment(service, full_auto)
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


def test_an_about_blank_iframe_shows_its_parents_origin(tmp_path: Path) -> None:
    """An about:blank iframe reports its parent's origin (task 327
    review), and that origin is the one on the card."""

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        try:
            fixture = PolicyFixture(tmp_path, 5)
            service = make_service(tmp_path)
            files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
            notes = tmp_path / "Documents" / "notes.txt"
            notes.parent.mkdir()
            notes.write_text("owner's own notes")
            try:
                full_auto = fixture.run("full_auto")
                await service.session()
                await service.view(full_auto.run_id).navigate(outer_url + "/blank.html")
                view = await wait_attachment(service, full_auto)
                asking = asyncio.create_task(
                    files.upload(
                        full_auto,
                        {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                    )
                )
                approval = await wait_pending(fixture)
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
