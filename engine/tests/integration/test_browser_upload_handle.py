"""Integration tests: one element handle from capture to upload (task 327 round 5).

Bundled Chromium, headless, against local fixture pages and local HTTP
servers, with the real approval gate, broker and policy store. Shared
helpers live in support.browser_verify."""

import asyncio
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from time import monotonic

import pytest
from playwright.async_api import ElementHandle, Page

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.inputs import InputFrame
from maxd.browser.driver.types import ElementRef
from maxd.desktop.service import DesktopService
from support.browser_upload import (
    NoDesktop,
    approved_upload,
    busy_on_frame_read,
    navigate_inner_on_fill,
    notes_file,
)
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


def _hold_frame_read(
    monkeypatch: pytest.MonkeyPatch, held: asyncio.Event, release: asyncio.Event
) -> None:
    """Hold the recheck's frame read, whichever driver call makes it.

    On dd1c421e the recheck re-resolves the ref through ``input_frame``
    (its second call); with the handle it reads ``handle_frame_url``.
    """
    original_input = RunFiles.input_frame
    calls = 0

    async def held_input(self: RunFiles, page: Page, ref: str, issued: ElementRef) -> InputFrame:
        nonlocal calls
        calls += 1
        if calls > 1:
            held.set()
            await release.wait()
        return await original_input(self, page, ref, issued)

    monkeypatch.setattr(RunFiles, "input_frame", held_input)
    if hasattr(RunFiles, "handle_frame_url"):
        original_url = RunFiles.handle_frame_url

        async def held_url(self: RunFiles, handle: ElementHandle) -> str:
            held.set()
            await release.wait()
            return await original_url(self, handle)

        monkeypatch.setattr(RunFiles, "handle_frame_url", held_url)


def test_an_iframe_that_navigates_after_the_recheck_gets_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The blocker (task 327 round 5, proved on the Mac): the recheck
    resolved the ref, read the frame and dropped the handle, then the
    fill resolved the same ref again. Playwright numbers elements from
    e1 in each new document while the frame prefix stays, so an iframe
    that navigated to another origin after the recheck received the
    file under the card's site. One handle now runs capture to upload,
    so the navigation ends as target-changed and nothing is uploaded.
    Fails on dd1c421e: the evil origin's page shows the file."""

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        evil_server = ThreadingHTTPServer(("127.0.0.1", 0), InnerSite)
        threading.Thread(target=evil_server.serve_forever, daemon=True).start()
        evil_url = f"http://127.0.0.1:{evil_server.server_address[1]}/evil.html"
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            # Kept from before: service.session() takes the session lock
            # the fill may already hold, which deadlocked this test on
            # dd1c421e instead of showing the file delivered (round 5).
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            navigate_inner_on_fill(monkeypatch, page, evil_url)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky, {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
                )
            )
            approval = await wait_pending(fixture)
            rows = {row.label: row.value for row in approval.details}
            assert rows["Site"] == f"http://localhost:{OuterSite.inner_port}"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            refused = await asyncio.wait_for(asking, 15)
            assert refused.is_error and "changed while waiting" in refused.text, refused.text
            look = await service.view(ask_risky.run_id, str).look()
            assert "nothing chosen" in look and "notes.txt" not in look, look
        finally:
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()
            evil_server.shutdown()

    asyncio.run(run())


def test_a_run_stopped_during_the_frame_read_uploads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 5): the live refusal was read at the top
    of the recheck, before awaits that can take the action timeout, so
    a Stop during the frame read still uploaded. It is read last now.
    Fails on dd1c421e: the file is delivered."""

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        held, release = asyncio.Event(), asyncio.Event()
        _hold_frame_read(monkeypatch, held, release)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky, {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
                )
            )
            approval = await wait_pending(fixture)
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            await asyncio.wait_for(held.wait(), 10)
            fixture.tokens.revoke(fixture.token_for(ask_risky))
            release.set()
            refused = await asyncio.wait_for(asking, 15)
            assert refused.is_error and "run has ended" in refused.text, refused.text
            assert "nothing chosen" in await service.view(ask_risky.run_id, str).look()
        finally:
            release.set()
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_the_owner_taking_control_during_the_frame_read_uploads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 5): the owner-control refusal was read at
    the top of the recheck, before the frame read's awaits, so taking
    control in the live view during it still uploaded. It is read last
    now. Fails on dd1c421e: the file is delivered."""
    from maxd.agent.tools.owner_control import controlled_tools

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        desktop = DesktopService(NoDesktop(), monotonic)
        tools = controlled_tools(
            service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
        )
        notes = notes_file(tmp_path)
        held, release = asyncio.Event(), asyncio.Event()
        _hold_frame_read(monkeypatch, held, release)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            asking = asyncio.create_task(
                tools.call(
                    ask_risky,
                    "browser_upload",
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                )
            )
            approval = await wait_pending(fixture)
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            await asyncio.wait_for(held.wait(), 10)
            service.owner_control.take_over(ask_risky.run_id, "phone")
            release.set()
            refused = await asyncio.wait_for(asking, 15)
            assert refused.is_error and "run has ended" in refused.text, refused.text
            assert "nothing chosen" in await service.view(ask_risky.run_id, str).look()
        finally:
            release.set()
            await desktop.close()
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_the_owner_taking_control_during_a_busy_frame_uploads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 5 re-check, proved by probe): the
    file-input check ran in the fill, after the last owner-control
    check, and ElementHandle.evaluate has no timeout, so an inner
    frame in a busy loop held it past the owner taking control and
    set_input_files still delivered. The check is in the recheck now,
    bounded, before the live refusal is read. Fails on ad22cfc3: the
    file is delivered after the take-over."""
    from maxd.agent.tools.owner_control import controlled_tools

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        desktop = DesktopService(NoDesktop(), monotonic)
        tools = controlled_tools(
            service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
        )
        notes = notes_file(tmp_path)
        busy = asyncio.Event()
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            busy_on_frame_read(monkeypatch, page, busy)
            asking = await approved_upload(
                fixture,
                tools.call(
                    ask_risky,
                    "browser_upload",
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                ),
            )
            await asyncio.wait_for(busy.wait(), 10)
            await asyncio.sleep(0.3)
            service.owner_control.take_over(ask_risky.run_id, "phone")
            refused = await asyncio.wait_for(asking, 15)
            assert refused.is_error and "run has ended" in refused.text, refused.text
            assert "nothing chosen" in await service.view(ask_risky.run_id, str).look()
        finally:
            await desktop.close()
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_sandboxed_http_iframe_shows_its_true_site(tmp_path: Path) -> None:
    """The decision (task 327 round 5): a sandboxed http(s) iframe's
    document came from that server, so the card shows the frame's own
    site and the upload proceeds after approval. Only about:blank,
    srcdoc, data: and blob: frames have no site to show."""

    async def run() -> None:
        inner_server = ThreadingHTTPServer(("127.0.0.1", 0), InnerSite)
        threading.Thread(target=inner_server.serve_forever, daemon=True).start()
        inner_port = inner_server.server_address[1]
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        page = tmp_path / "sandboxed-http.html"
        page.write_text(
            "<!doctype html><title>Outer</title>"
            f'<iframe sandbox="allow-scripts" src="http://localhost:{inner_port}/inner.html" '
            'style="width:600px;height:400px"></iframe>'
        )
        try:
            ask_risky = fixture.run("ask_risky")
            await open_page(service, ask_risky, page)
            view = await wait_attachment(service, ask_risky)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky, {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
                )
            )
            approval = await wait_pending(fixture)
            rows = {row.label: row.value for row in approval.details}
            assert rows["Site"] == f"http://localhost:{inner_port}", rows
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asyncio.wait_for(asking, 15)
            assert not sent.is_error, sent.text
            assert "notes.txt:17" in await service.view(ask_risky.run_id, str).look()
        finally:
            await service.close()
            inner_server.shutdown()

    asyncio.run(run())
