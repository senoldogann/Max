"""Integration tests: uploads refused before or at the gate (task 327).

Bundled Chromium, headless, against local fixture pages, with the real
approval gate, broker and policy store. Split from
test_browser_verify_upload.py by topic; shared helpers live in
support.browser_verify."""

import asyncio
import os
import threading
from collections.abc import Sequence
from pathlib import Path

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.agent.tools.upload_plan import NamedFile
from maxd.agent.tools.upload_read import UploadFiles, read_payloads
from support.browser_verify import FORM, make_service, open_page, ref, wait_pending
from support.policy_fixture import PolicyFixture


def test_a_file_over_the_upload_cap_is_refused_naming_the_limit(tmp_path: Path) -> None:
    """Files are read into memory under one named 48 MB total cap (task 327)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        full_auto = fixture.run("full_auto")
        downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
        downloads.mkdir(parents=True)
        (downloads / "big.bin").write_bytes(b"x" * (51 * 1024 * 1024))
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            view = await open_page(service, full_auto, page)
            refused = await files.upload(
                full_auto, {"files": ["big.bin"], "ref": ref(view, "button", "Attachment")}
            )
            assert refused.is_error and "together are larger than 48.0 MB" in refused.text
            assert "nothing chosen" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_name_the_card_cannot_show_exactly_is_refused(tmp_path: Path) -> None:
    """The bug (task 327 review): the card cleans labels, so a double
    space or a tab in a path was approved spelled differently from the
    file sent. Such a name is refused before the gate."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        folder = tmp_path / "Documents"
        folder.mkdir()
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, page)
            attachment = ref(view, "button", "Attachment")
            for name in ("two  spaces.txt", "tab\tname.txt"):
                odd = folder / name
                odd.write_text("odd")
                refused = await files.upload(ask_risky, {"files": [str(odd)], "ref": attachment})
                assert refused.is_error and "cannot show" in refused.text
                assert "rename or copy" in refused.text
            assert fixture.store.list(["pending"], 10) == []
        finally:
            await service.close()

    asyncio.run(run())


def test_a_fifo_upload_is_refused_without_asking(tmp_path: Path) -> None:
    """The bug (task 327 review): naming a FIFO froze the engine on an
    open that waits for a writer. It is refused at once, before the gate."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        fifo = tmp_path / "Documents" / "pipe"
        fifo.parent.mkdir()
        os.mkfifo(fifo)
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, page)
            refused = await asyncio.wait_for(
                files.upload(
                    ask_risky,
                    {"files": [str(fifo)], "ref": ref(view, "button", "Attachment")},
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
        service = make_service(tmp_path)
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
        page.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, page)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky,
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                )
            )
            approval = await wait_pending(fixture)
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
        service = make_service(tmp_path)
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
        page.write_text(FORM)
        try:
            full_auto = fixture.run("full_auto")
            downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
            downloads.mkdir(parents=True)
            (downloads / "one.bin").write_bytes(b"x" * 6)
            (downloads / "two.bin").write_bytes(b"y" * 6)
            view = await open_page(service, full_auto, page)
            refused = await files.upload(
                full_auto,
                {"files": ["one.bin", "two.bin"], "ref": ref(view, "button", "Attachment")},
            )
            assert refused.is_error and "together are larger than 10 bytes" in refused.text
            assert fixture.store.list(["pending"], 10) == []
            assert "nothing chosen" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_run_download_names_that_together_overflow_the_card_are_refused(
    tmp_path: Path,
) -> None:
    """The bug (task 327 round 4): several run-download names are joined
    into one Files row that the card cuts at 300 characters, and each
    name was only checked alone, so the owner could approve a row that
    hides the last names. The joined row is checked as shown, and the
    refusal asks for smaller groups, not a rename (round 5)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        full_auto = fixture.run("full_auto")
        downloads = tmp_path / "runs" / full_auto.run_id / "downloads"
        downloads.mkdir(parents=True)
        names = [f"{letter * 80}.txt" for letter in "abcd"]
        for name in names:
            (downloads / name).write_text("x")
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            view = await open_page(service, full_auto, page)
            arguments: JsonObject = {
                "files": [name for name in names],
                "ref": ref(view, "button", "Attachment"),
            }
            refused = await files.upload(full_auto, arguments)
            assert refused.is_error and "smaller groups" in refused.text, refused.text
            assert "rename" not in refused.text
            assert fixture.store.list(["pending"], 10) == []
            assert "nothing chosen" in await service.view(full_auto.run_id, str).look()
        finally:
            await service.close()

    asyncio.run(run())


def _two_downloads(tmp_path: Path, run_id: str) -> None:
    downloads = tmp_path / "runs" / run_id / "downloads"
    downloads.mkdir(parents=True)
    (downloads / "one.txt").write_text("one")
    (downloads / "two.txt").write_text("two")


def test_two_files_to_a_one_file_input_are_refused_before_the_card(tmp_path: Path) -> None:
    """The bug (task 327 round 8): two of the run's downloads given
    to an input that takes one reached the fill, Playwright raised
    before setting anything, and the result said "the page may
    already have the files", hiding the real reason. Refused before
    the approval card now, naming the count. Fails on 98631ed8: the
    card is asked (this call waits), or the may-have result."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            _two_downloads(tmp_path, ask_risky.run_id)
            view = await open_page(service, ask_risky, page)
            browser_page = (await service.session()).page_of(ask_risky.run_id)
            assert browser_page is not None
            await browser_page.evaluate(
                "document.querySelector('input[type=file]').removeAttribute('multiple')"
            )
            refused = await asyncio.wait_for(
                files.upload(
                    ask_risky,
                    {
                        "files": ["one.txt", "two.txt"],
                        "ref": ref(view, "button", "Attachment"),
                    },
                ),
                10,
            )
            assert refused.is_error and "You gave 2 files" in refused.text, refused.text
            assert "takes one file" in refused.text, refused.text
            assert "may already have" not in refused.text, refused.text
            assert fixture.store.list(["pending"], 10) == []
            assert "nothing chosen" in await service.view(ask_risky.run_id, str).look()
        finally:
            await service.close()

    asyncio.run(run())


def test_two_files_to_a_one_file_chooser_are_refused_before_the_card(tmp_path: Path) -> None:
    """The same refusal on the chooser path (task 327 round 8), from
    ``chooser.is_multiple()``. Fails on 98631ed8: the card is asked,
    or the may-have result after it."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            _two_downloads(tmp_path, ask_risky.run_id)
            await open_page(service, ask_risky, page)
            browser_page = (await service.session()).page_of(ask_risky.run_id)
            assert browser_page is not None
            await browser_page.evaluate(
                "const input = document.querySelector('input[type=file]');"
                "input.removeAttribute('multiple'); input.click()"
            )
            async with asyncio.timeout(10):
                while service.view(ask_risky.run_id, str).chooser() is None:
                    await asyncio.sleep(0.05)
            refused = await asyncio.wait_for(
                files.upload(ask_risky, {"files": ["one.txt", "two.txt"]}), 10
            )
            assert refused.is_error and "You gave 2 files" in refused.text, refused.text
            assert "takes one file" in refused.text, refused.text
            assert "may already have" not in refused.text, refused.text
            assert fixture.store.list(["pending"], 10) == []
            assert "nothing chosen" in await service.view(ask_risky.run_id, str).look()
        finally:
            await service.close()

    asyncio.run(run())
