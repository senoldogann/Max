"""Integration tests: the bounded upload fill and its failures (task 327 rounds 7, 8).

Bundled Chromium, headless, against local HTTP servers, with the real
approval gate, broker and policy store. Shared helpers live in
support.browser_upload and support.browser_verify.
"""

import asyncio
from pathlib import Path
from time import monotonic

import pytest
from playwright.async_api import ElementHandle, FileChooser, FilePayload, Frame, Page

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.inputs import FileInputs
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
from support.browser_verify import (
    make_service,
    make_service_with_action_timeout,
    ref,
    serve_pair,
    wait_attachment,
)
from support.policy_fixture import PolicyFixture

#: The three timeout tests run Chromium with a short action timeout and a page
#: that spins strictly longer than it, so the real timeout path still fires.
ACTION_TIMEOUT_MS = 500
SPIN_SECONDS = 1.5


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
        service = make_service_with_action_timeout(tmp_path, ACTION_TIMEOUT_MS)
        desktop = DesktopService(NoDesktop(), monotonic)
        tools = controlled_tools(
            service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
        )
        notes = notes_file(tmp_path)
        filling = asyncio.Event()
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            on_fill(monkeypatch, busy_inner(SPIN_SECONDS, filling), page)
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
        service = make_service_with_action_timeout(tmp_path, ACTION_TIMEOUT_MS)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            on_fill(monkeypatch, blocking_change(SPIN_SECONDS), page)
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
        detached: bool = False,
    ) -> None:
        await blocking_change(SPIN_SECONDS)(page)
        await original_answer(self, run_id, chooser, files, page, refusal, detached)

    monkeypatch.setattr(RunFiles, "answer", blocking_answer)

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service_with_action_timeout(tmp_path, ACTION_TIMEOUT_MS)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            inner = await inner_frame(page)
            await inner.evaluate("document.querySelector('input[type=file]').click()")
            async with asyncio.timeout(10):
                while service.view(ask_risky.run_id, str).chooser() is None:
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


def _hold_first_step(
    monkeypatch: pytest.MonkeyPatch, entered: asyncio.Event, release: asyncio.Event
) -> None:
    """Hold the fill inside its first step, the bounded owner_frame
    read, until ``release``. The test takes control while that step
    is open, so only the refusal read after it can refuse: no spin,
    no clock, and one patch for the ref path and the chooser path
    (task 327 re-check 9, finding 1)."""
    original = FileInputs._owner_frame  # pyright: ignore[reportPrivateUsage]

    async def held(self: FileInputs, handle: ElementHandle) -> Frame | None:
        entered.set()
        await release.wait()
        return await original(self, handle)

    monkeypatch.setattr(FileInputs, "_owner_frame", held)


async def _takeover_during_the_first_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, chooser_path: bool
) -> None:
    """On either path: the upload is approved, the fill enters its
    first step, the owner takes control, and only then does the step
    answer."""
    from maxd.agent.tools.owner_control import controlled_tools

    inner_server, outer_server, outer_url = serve_pair()
    fixture = PolicyFixture(tmp_path, 5)
    service = make_service(tmp_path)
    desktop = DesktopService(NoDesktop(), monotonic)
    tools = controlled_tools(
        service, desktop, fixture.gate, home=tmp_path, data_dir=tmp_path / "data"
    )
    notes = notes_file(tmp_path)
    entered = asyncio.Event()
    release = asyncio.Event()
    try:
        ask_risky = fixture.run("ask_risky")
        await service.session()
        await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
        view = await wait_attachment(service, ask_risky)
        page = (await service.session()).page_of(ask_risky.run_id)
        assert page is not None
        _hold_first_step(monkeypatch, entered, release)
        if chooser_path:
            inner = await inner_frame(page)
            await inner.evaluate("document.querySelector('input[type=file]').click()")
            async with asyncio.timeout(10):
                while service.view(ask_risky.run_id, str).chooser() is None:
                    await asyncio.sleep(0.05)
            arguments: JsonObject = {"files": [str(notes)]}
        else:
            arguments = {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
        asking = await approved_upload(fixture, tools.call(ask_risky, "browser_upload", arguments))
        await asyncio.wait_for(entered.wait(), 10)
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


def test_a_takeover_during_the_fills_first_step_gets_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 round 8, proved by probe): a frame busy for
    less than the bound answered the fill's first step inside it,
    the owner took control during that wait, and nothing read the
    live refusal again after the step, so the file was delivered as
    a success with the take-over note. The 7 s test above missed it:
    that spin outlasts the bound. The step is held at a gate here
    and released after the take-over, so the refusal read between
    the two steps is what the result depends on. Fails on 98631ed8,
    and on a fill that reads the refusal only before the step:
    success, and the input holds the file."""
    asyncio.run(_takeover_during_the_first_step(tmp_path, monkeypatch, False))


def test_a_takeover_during_the_choosers_first_step_gets_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same on the chooser path (task 327 round 8): the chooser
    was answered after a take-over that came during its first step.
    Fails on 98631ed8: success, and the input holds the file."""
    asyncio.run(_takeover_during_the_first_step(tmp_path, monkeypatch, True))


def test_an_input_replaced_during_the_fill_is_not_a_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recheck read the input as connected, the page replaced
    it during the next round trip, and the fill set the detached
    node, so the result was a plain success while the visible
    input stayed empty. The fill is held at the on_fill gate here
    and the input is replaced there, before the files are set, so
    no sleep decides the result. The record installed on the
    input reads it out of the page when the files are given."""

    async def replace_input(page: Page) -> None:
        inner = await inner_frame(page)
        await inner.evaluate(
            "const old = document.querySelector('input[type=file]');"
            "old.replaceWith(old.cloneNode())"
        )

    async def run() -> None:
        inner_server, outer_server, outer_url = serve_pair()
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(outer_url + "/")
            view = await wait_attachment(service, ask_risky)
            page = (await service.session()).page_of(ask_risky.run_id)
            assert page is not None
            on_fill(monkeypatch, replace_input, page)
            asking = await approved_upload(
                fixture,
                files.upload(
                    ask_risky, {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
                ),
            )
            result = await asyncio.wait_for(asking, 15)
            assert result.is_error, result.text
            assert "was no longer in the page when the files were given" in result.text
            assert "if it does not show the files" in result.text, result.text
            assert "did not get" not in result.text, result.text
            assert "may already have the files" not in result.text, result.text
            inner = await inner_frame(page)
            visible_files = await inner.evaluate(
                "document.querySelector('input[type=file]').files.length"
            )
            assert visible_files == 0
        finally:
            await service.close()
            inner_server.shutdown()
            outer_server.shutdown()

    asyncio.run(run())
