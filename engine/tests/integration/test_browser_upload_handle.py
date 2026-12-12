"""Integration tests: one element handle from capture to upload (task 327 round 5).

Bundled Chromium, headless, against local fixture pages and local HTTP
servers, with the real approval gate, broker and policy store. Shared
helpers live in support.browser_verify."""

import asyncio
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.async_api import ElementHandle, FilePayload, Page

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.browser.driver.files import InputFrame, RunFiles
from maxd.browser.driver.types import ElementRef
from maxd.desktop.input import Step
from maxd.desktop.service import DesktopService, PreparedControl, Snapshot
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


class _NoDesktop:
    """A desktop driver the browser-only tests never reach."""

    def identify(self, app: str | None) -> str:
        raise AssertionError("desktop not used")

    def read(self, app: str | None) -> Snapshot:
        raise AssertionError("desktop not used")

    def focus(self, app: str) -> None:
        raise AssertionError("desktop not used")

    def restore_focus(self) -> str | None:
        return None

    def prepare(self, snapshot: Snapshot, key: int, step: Step) -> PreparedControl:
        raise AssertionError("desktop not used")


def _notes(tmp_path: Path) -> Path:
    notes = tmp_path / "Documents" / "notes.txt"
    notes.parent.mkdir()
    notes.write_text("owner's own notes")
    return notes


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
        notes = _notes(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            # Kept from before: service.session() takes the session lock
            # the fill may already hold, which deadlocked this test on
            # dd1c421e instead of showing the file delivered (round 5).
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            original_fill = RunFiles.fill_file_input

            async def navigating_fill(
                self: RunFiles, handle: ElementHandle, files: list[FilePayload]
            ) -> None:
                await page.evaluate(f"document.querySelector('iframe').src = '{evil_url}'")
                async with asyncio.timeout(10):
                    while True:
                        evil = [frame for frame in page.frames if frame.url.endswith("/evil.html")]
                        if evil and await evil[0].evaluate(
                            "document.querySelector('input[type=file]') !== null"
                        ):
                            break
                        await asyncio.sleep(0.05)
                await original_fill(self, handle, files)

            monkeypatch.setattr(RunFiles, "fill_file_input", navigating_fill)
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
            look = await service.view(ask_risky.run_id).look()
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
        notes = _notes(tmp_path)
        held, release = asyncio.Event(), asyncio.Event()
        _hold_frame_read(monkeypatch, held, release)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id).navigate(outer_url + "/")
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
            assert "nothing chosen" in await service.view(ask_risky.run_id).look()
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
        desktop = DesktopService(_NoDesktop())
        tools = controlled_tools(
            service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
        )
        notes = _notes(tmp_path)
        held, release = asyncio.Event(), asyncio.Event()
        _hold_frame_read(monkeypatch, held, release)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id).navigate(outer_url + "/")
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
            assert refused.is_error and "owner took control" in refused.text, refused.text
            assert "nothing chosen" in await service.view(ask_risky.run_id).look()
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
        desktop = DesktopService(_NoDesktop())
        tools = controlled_tools(
            service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
        )
        notes = _notes(tmp_path)
        busy = asyncio.Event()
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            original_url = RunFiles.handle_frame_url

            async def busy_url(self: RunFiles, handle: ElementHandle) -> str:
                url = await original_url(self, handle)
                inner = [frame for frame in page.frames if frame.url.endswith("/inner.html")]
                assert inner
                # The frame's main thread spins for 3 s starting now, so
                # the next evaluate on it cannot answer until it ends.
                await inner[0].evaluate(
                    "setTimeout(() => { const end = Date.now() + 3000;"
                    " while (Date.now() < end) {} }, 0)"
                )
                await asyncio.sleep(0.2)
                busy.set()
                return url

            monkeypatch.setattr(RunFiles, "handle_frame_url", busy_url)
            asking = asyncio.create_task(
                tools.call(
                    ask_risky,
                    "browser_upload",
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                )
            )
            approval = await wait_pending(fixture)
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            await asyncio.wait_for(busy.wait(), 10)
            await asyncio.sleep(0.3)
            service.owner_control.take_over(ask_risky.run_id, "phone")
            refused = await asyncio.wait_for(asking, 15)
            assert refused.is_error and "owner took control" in refused.text, refused.text
            assert "nothing chosen" in await service.view(ask_risky.run_id).look()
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
        notes = _notes(tmp_path)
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
            assert "notes.txt:17" in await service.view(ask_risky.run_id).look()
        finally:
            await service.close()
            inner_server.shutdown()

    asyncio.run(run())
