"""Integration tests: a chooser from a never-attached file input (task 503).

Many sites open the file chooser from an input they never attach
to the document. That chooser takes the files; a ref to a detached
input is still refused, with a sentence that says why, and a
chooser input that was in the page and then left it is not the
never-attached case.
"""

import asyncio
from pathlib import Path

from playwright.async_api import FilePayload, async_playwright

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.browser.driver.inputs import FileInputs
from maxd.browser.driver.types import UploadRefusal, UploadReplacedError
from support.browser_upload import notes_file
from support.browser_verify import make_service, ref, wait_pending
from support.policy_fixture import PolicyFixture

_PAYLOAD: list[FilePayload] = [
    {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"seventeen bytes!!"}
]

_NEVER_ATTACHED = """<!doctype html><title>Upload</title>
<button id="up">Upload a file</button>
<div id="out">nothing chosen</div>
<script>
document.getElementById('up').addEventListener('click', () => {
  const input = document.createElement('input');
  input.type = 'file';
  input.addEventListener('change', () => {
    document.getElementById('out').textContent =
      [...input.files].map((f) => f.name + ':' + f.size).join(',');
  });
  input.click();
});
</script>"""

_ATTACHED = """<!doctype html><title>Upload</title>
<label>Attachment <input type="file" id="attachment"
  onchange="out.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="out">nothing chosen</div>"""


def _no_refusal() -> None:
    return None


_NO_REFUSAL: UploadRefusal = _no_refusal


def test_a_chooser_from_a_never_attached_input_takes_the_files(tmp_path: Path) -> None:
    """Task 503, from the task 489 review: the agent clicks a
    button whose handler creates a file input it never attaches
    and clicks it; answering that chooser was refused at capture
    as detached, with a sentence that did not say why. The page
    opened the chooser, so its input gets the files: the card
    names that, the result names that, and the page's change
    listener has the file."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            page = tmp_path / "upload.html"
            page.write_text(_NEVER_ATTACHED)
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(page.as_uri())
            looked = await tools.look(ask_risky, {})
            assert not looked.is_error, looked.text
            acted = await tools.act(
                ask_risky,
                {
                    "steps": [
                        {"action": "click", "ref": ref(looked.text, "button", "Upload a file")}
                    ]
                },
            )
            assert not acted.is_error, acted.text
            assert "opened a file chooser" in acted.text, acted.text
            asking = asyncio.create_task(files.upload(ask_risky, {"files": [str(notes)]}))
            approval = await wait_pending(fixture)
            assert any(
                row.label == "Control" and "chooser the page opened" in row.value
                for row in approval.details
            ), approval.details
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            result = await asyncio.wait_for(asking, 15)
            assert not result.is_error, result.text
            assert "chooser the page opened" in result.text, result.text
            assert "notes.txt:17" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_ref_to_a_detached_input_is_refused_saying_why(tmp_path: Path) -> None:
    """Task 503: a ref must point at something the owner can see,
    so a detached input by ref stays refused -- but the sentence
    says the input is no longer in the page, not that the page
    could not be read."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = notes_file(tmp_path)
        try:
            ask_risky = fixture.run("ask_risky")
            page = tmp_path / "upload.html"
            page.write_text(_ATTACHED)
            await service.session()
            await service.view(ask_risky.run_id, str).navigate(page.as_uri())
            looked = await tools.look(ask_risky, {})
            assert not looked.is_error, looked.text
            target = ref(looked.text, "button", "Attachment")
            asking = asyncio.create_task(
                files.upload(ask_risky, {"files": [str(notes)], "ref": target})
            )
            approval = await wait_pending(fixture)
            live = (await service.session()).page_of(ask_risky.run_id)
            assert live is not None
            await live.evaluate("document.getElementById('attachment').remove()")
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            result = await asyncio.wait_for(asking, 15)
            assert result.is_error, result.text
            assert "no longer in the page" in result.text, result.text
            assert "could not read" not in result.text, result.text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_chooser_input_that_left_the_page_is_not_never_attached() -> None:
    """Task 503: the record tells the two apart. A chooser input
    already out of the page when the upload starts (the page
    opened the chooser from it) takes the files as a success; a
    chooser input that was in the page at that point and is out
    of it when the files are given reads as replaced."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(_NEVER_ATTACHED)
                async with page.expect_file_chooser() as opened:
                    await page.click("#up")
                chooser = await opened.value
                await FileInputs(5000).answer_chooser(chooser, _PAYLOAD, _NO_REFUSAL, detached=True)
                assert await page.evaluate("document.getElementById('out').textContent") == (
                    "notes.txt:17"
                )

                page = await browser.new_page()
                await page.set_content(_ATTACHED)
                async with page.expect_file_chooser() as opened:
                    await page.click("#attachment")
                chooser = await opened.value
                await page.evaluate("document.getElementById('attachment').remove()")
                error: Exception | None = None
                try:
                    await FileInputs(5000).answer_chooser(
                        chooser, _PAYLOAD, _NO_REFUSAL, detached=False
                    )
                except Exception as raised:
                    error = raised
                assert isinstance(error, UploadReplacedError), error
            finally:
                await browser.close()

    asyncio.run(run())
