"""Integration tests: the bounded upload fill and its failures (task 327 rounds 7, 8).

Bundled Chromium, headless, against local HTTP servers, with the real
approval gate, broker and policy store. Shared helpers live in
support.browser_upload and support.browser_verify.
"""

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import FileChooser, FilePayload, Page

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.types import UploadRefusal
from maxd.desktop.service import DesktopService
from support.browser_upload import (
    NoDesktop,
    approved_upload,
    blocking_change,
    busy_inner,
    inner_frame,
    look_eventually,
    notes_file,
    on_fill,
)
from support.browser_verify import make_service, ref, serve_pair, wait_attachment
from support.policy_fixture import PolicyFixture


def test_a_takeover_during_a_busy_fill_gets_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 7, proved by probe): set_input_files
    awaits owner_frame() with no timeout inside, so a frame that
    turned busy after the last refusal check held the fill past the
    owner taking control and then delivered. The fill bounds
    owner_frame itself now. Fails on 49733308: the result is success
    after the loop and the input holds the file."""
    from maxd.agent.tools.owner_control import controlled_tools

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        desktop = DesktopService(NoDesktop())
        tools = controlled_tools(
            service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
        )
        notes = notes_file(tmp_path)
        filling = asyncio.Event()
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            on_fill(monkeypatch, busy_inner(7, filling), page)
            asking = await approved_upload(
                fixture,
                tools.call(
                    ask_risky,
                    "browser_upload",
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                ),
            )
            await asyncio.wait_for(filling.wait(), 10)
            await asyncio.sleep(0.5)
            service.owner_control.take_over(ask_risky.run_id, "phone")
            refused = await asyncio.wait_for(asking, 15)
            assert refused.is_error and "changed while waiting" in refused.text, refused.text
            look = await look_eventually(service, ask_risky.run_id, "nothing chosen")
            assert "notes.txt" not in look, look
        finally:
            await desktop.close()
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_blocking_change_listener_says_the_page_may_have_the_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 7, proved by probe): setInputFiles sets
    the files and dispatches change in one evaluate; a change
    listener that busy-loops made the fill time out after delivery,
    and every fill error read as target-changed, telling the owner
    the upload did not happen when it did. Fails on 49733308: the
    result is the page-changed text while the input holds the file."""

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            on_fill(monkeypatch, blocking_change(7), page)
            asking = await approved_upload(
                fixture,
                files.upload(
                    ask_risky, {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
                ),
            )
            result = await asyncio.wait_for(asking, 15)
            assert result.is_error and "may already have the files" in result.text, result.text
            assert "changed while waiting" not in result.text, result.text
            await look_eventually(service, ask_risky.run_id, "notes.txt:17")
        finally:
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def test_a_blocking_change_on_the_chooser_says_the_page_may_have_the_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same shape on the chooser path (task 327 round 7):
    chooser.set_files timed out after the files were set and the
    blocking change listener ran, and the result read as a plain
    timeout. It is the unconfirmed result now. Fails on 49733308:
    no may-have text, while the input holds the file."""
    original_answer = RunFiles.answer

    async def blocking_answer(
        self: RunFiles,
        run_id: str,
        chooser: FileChooser,
        files: list[FilePayload],
        page: Page,
        refusal: UploadRefusal,
    ) -> None:
        await blocking_change(7)(page)
        await original_answer(self, run_id, chooser, files, page, refusal)

    monkeypatch.setattr(RunFiles, "answer", blocking_answer)

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id).navigate(outer_url + "/")
            await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            inner = await inner_frame(page)
            await inner.evaluate("document.querySelector('input[type=file]').click()")
            async with asyncio.timeout(10):
                while service.view(ask_risky.run_id).chooser() is None:
                    await asyncio.sleep(0.05)
            asking = await approved_upload(
                fixture, files.upload(ask_risky, {"files": [str(notes)]})
            )
            result = await asyncio.wait_for(asking, 15)
            assert result.is_error and "may already have the files" in result.text, result.text
            await look_eventually(service, ask_risky.run_id, "notes.txt:17")
        finally:
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())


def _hold_busy_first_step(
    monkeypatch: pytest.MonkeyPatch,
    page: Page,
    chooser_path: bool,
    filling: asyncio.Event,
    release: asyncio.Event,
) -> None:
    """Spin the inner frame at the fill, then hold the fill itself
    until ``release``: the take-over happens while the fill is held,
    so the result depends on that event, not on a time margin
    against the spin or the bound (task 327 round 9, finding 4)."""

    async def before(hook_page: Page) -> None:
        await busy_inner(4, filling)(hook_page)
        await release.wait()

    if not chooser_path:
        on_fill(monkeypatch, before, page)
        return
    original_answer = RunFiles.answer

    async def busy_answer(
        self: RunFiles,
        run_id: str,
        chooser: FileChooser,
        files: list[FilePayload],
        answer_page: Page,
        refusal: UploadRefusal,
    ) -> None:
        await before(answer_page)
        await original_answer(self, run_id, chooser, files, answer_page, refusal)

    monkeypatch.setattr(RunFiles, "answer", busy_answer)


async def _takeover_during_a_busy_first_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chooser_path: bool
) -> None:
    """The round 8 probe, on either path: the inner frame spins for
    4 s (inside the 5 s bound) starting at the fill, and the owner
    takes control while the fill is held at the gate."""
    from maxd.agent.tools.owner_control import controlled_tools

    inner_server, outer_server, outer_url = serve_pair()
    fixture = PolicyFixture(tmp_path, 5)
    service = make_service(tmp_path)
    desktop = DesktopService(NoDesktop())
    tools = controlled_tools(
        service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
    )
    notes = notes_file(tmp_path)
    filling = asyncio.Event()
    release = asyncio.Event()
    try:
        ask_risky = fixture.run("ask_risky")
        await service.session()
        await service.view(ask_risky.run_id).navigate(outer_url + "/")
        view = await wait_attachment(service, ask_risky)
        page = (await service.session()).page_of(ask_risky.run_id)
        assert page is not None
        _hold_busy_first_step(monkeypatch, page, chooser_path, filling, release)
        if chooser_path:
            inner = await inner_frame(page)
            await inner.evaluate("document.querySelector('input[type=file]').click()")
            async with asyncio.timeout(10):
                while service.view(ask_risky.run_id).chooser() is None:
                    await asyncio.sleep(0.05)
            arguments: JsonObject = {"files": [str(notes)]}
        else:
            arguments = {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
        asking = await approved_upload(fixture, tools.call(ask_risky, "browser_upload", arguments))
        await asyncio.wait_for(filling.wait(), 10)
        service.owner_control.take_over(ask_risky.run_id, "phone")
        release.set()
        refused = await asyncio.wait_for(asking, 15)
        assert refused.is_error and "run has ended" in refused.text, refused.text
        look = await look_eventually(service, ask_risky.run_id, "nothing chosen")
        assert "notes.txt" not in look, look
    finally:
        release.set()
        await desktop.close()
        await service.close()
        inner_server.shutdown()
        outer_server.shutdown()


def test_a_takeover_during_a_four_second_busy_fill_gets_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 8, proved by probe): the frame spins
    for 4 s, inside the 5 s bound, the owner takes control during
    that spin, and nothing read the live refusal again after the
    bounded owner_frame step, so the file was delivered as a
    success with the take-over note. The 7 s test above missed it:
    that spin outlasts the bound. Round 9: the fill is held at a
    gate until the take-over is done, so no time margin decides
    the result. Fails on 98631ed8: success, and the input holds
    the file."""
    asyncio.run(_takeover_during_a_busy_first_step(tmp_path, monkeypatch, False))


def test_a_takeover_during_a_four_second_busy_chooser_gets_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same probe on the chooser path (task 327 round 8):
    answer_chooser's bounded owner_frame step answered inside the
    bound and the chooser was answered after the take-over. Fails
    on 98631ed8: success, and the input holds the file."""
    asyncio.run(_takeover_during_a_busy_first_step(tmp_path, monkeypatch, True))
