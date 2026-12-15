"""Integration tests: the file-input check before the card and in the
recheck (task 327 round 9).

Bundled Chromium, headless, against local fixture pages, with the real
approval gate, broker and policy store. Shared helpers live in
support.browser_upload and support.browser_verify.
"""

import asyncio
from pathlib import Path

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.browser.service import BrowserService
from support.browser_upload import notes_file
from support.browser_verify import FORM, make_service, open_page, ref, wait_pending
from support.policy_fixture import PolicyFixture

_FOLDER = "document.querySelector('input[type=file]').setAttribute('webkitdirectory', '')"
_REPLACE = (
    "const input = document.querySelector('input[type=file]');input.replaceWith(input.cloneNode())"
)


async def _open_chooser(service: BrowserService, run_id: str) -> None:
    page = (await service.session()).page_of(run_id)
    assert page is not None
    await page.evaluate("document.querySelector('input[type=file]').click()")
    async with asyncio.timeout(10):
        while service.view(run_id, str).chooser() is None:
            await asyncio.sleep(0.05)


async def _folder_upload(tmp_path: Path, chooser_path: bool) -> None:
    fixture = PolicyFixture(tmp_path, 5)
    service = make_service(tmp_path)
    files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
    notes = notes_file(tmp_path)
    page = tmp_path / "form.html"
    page.write_text(FORM)
    try:
        ask_risky = fixture.run("ask_risky")
        view = await open_page(service, ask_risky, page)
        browser_page = (await service.session()).page_of(ask_risky.run_id)
        assert browser_page is not None
        await browser_page.evaluate(_FOLDER)
        if chooser_path:
            await _open_chooser(service, ask_risky.run_id)
            arguments: JsonObject = {"files": [str(notes)]}
        else:
            arguments = {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
        refused = await asyncio.wait_for(files.upload(ask_risky, arguments), 10)
        assert refused.is_error and "takes a folder" in refused.text, refused.text
        assert "uploads files only" in refused.text, refused.text
        assert "may already have" not in refused.text, refused.text
        assert fixture.store.list(["pending"], 10) == []
        assert "nothing chosen" in await service.view(ask_risky.run_id, str).look()
    finally:
        await service.close()


def test_a_folder_input_is_refused_before_the_card(tmp_path: Path) -> None:
    """The bug (task 327 round 9, re-check 8 finding 1): a
    ``webkitdirectory`` input reached the approval card, Playwright
    refused the buffer upload before setting anything, and the
    result said "the page may already have the files", inviting a
    retry with another card. Refused before the card now. Fails on
    2539b259: the card is asked (this call waits)."""
    asyncio.run(_folder_upload(tmp_path, False))


def test_a_folder_chooser_is_refused_before_the_card(tmp_path: Path) -> None:
    """The same refusal on the chooser path (task 327 round 9): the
    check runs at capture there too, not only in the recheck. Fails
    on 2539b259: the card is asked (this call waits)."""
    asyncio.run(_folder_upload(tmp_path, True))


async def _replaced_upload(tmp_path: Path, chooser_path: bool) -> None:
    fixture = PolicyFixture(tmp_path, 5)
    service = make_service(tmp_path)
    files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
    notes = notes_file(tmp_path)
    page = tmp_path / "form.html"
    page.write_text(FORM)
    try:
        ask_risky = fixture.run("ask_risky")
        view = await open_page(service, ask_risky, page)
        browser_page = (await service.session()).page_of(ask_risky.run_id)
        assert browser_page is not None
        if chooser_path:
            await _open_chooser(service, ask_risky.run_id)
            arguments: JsonObject = {"files": [str(notes)]}
        else:
            arguments = {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
        asking = asyncio.create_task(files.upload(ask_risky, arguments))
        approval = await wait_pending(fixture)
        await browser_page.evaluate(_REPLACE)
        assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
        refused = await asyncio.wait_for(asking, 10)
        assert refused.is_error and "no longer in the page" in refused.text, refused.text
        assert "may already have" not in refused.text, refused.text
        chosen = await browser_page.evaluate(
            "document.querySelector('input[type=file]').files.length"
        )
        assert chosen == 0
        assert "nothing chosen" in await service.view(ask_risky.run_id, str).look()
    finally:
        await service.close()


def test_an_input_replaced_while_the_card_waited_is_refused_saying_why(
    tmp_path: Path,
) -> None:
    """The bug (task 327 round 9, re-check 8 finding 1): an input
    re-rendered (detached) while the card waited still evaluated as
    a file input and the fill went to the detached node, so the
    result was a success while the page's input stayed empty (the
    reviewer's probe expected Playwright's pre-set refusal reading
    as "the page may already have the files"). The recheck reads
    ``isConnected`` now and refuses saying the input is no longer
    in the page (task 503), with nothing said about files the
    page may have. Fails on 2539b259: success,
    and the page's input empty."""
    asyncio.run(_replaced_upload(tmp_path, False))


def test_a_chooser_input_replaced_while_the_card_waited_is_refused_saying_why(
    tmp_path: Path,
) -> None:
    """The same detached input on the chooser path (task 327 round
    9): the recheck checks the chooser's element too, and an input
    in the page at capture that left it is not the never-attached
    chooser input task 503 allows. Fails on
    2539b259: success, and the page's input empty."""
    asyncio.run(_replaced_upload(tmp_path, True))
