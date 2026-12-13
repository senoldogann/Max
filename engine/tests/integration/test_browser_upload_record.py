"""Integration tests: the in-page record an upload fill reads.

A one-shot capture listener on the input records whether the
``input`` event's composed path reached the window when the files
were given. The widget cases run through the real approval gate
on both paths; the listener shapes run the fill directly on a
bare Chromium page, where each page shape is exact.
"""

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import ElementHandle, FilePayload, async_playwright

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver.inputs import FileInputs
from maxd.browser.driver.types import UploadRefusal, UploadUnconfirmedError
from support.browser_upload import approved_upload, inner_frame, look_eventually, notes_file
from support.browser_verify import make_service, ref, serve_pair, wait_attachment
from support.policy_fixture import PolicyFixture

_PAYLOAD: list[FilePayload] = [
    {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"seventeen bytes!!"}
]


def _no_refusal() -> None:
    return None


_NO_REFUSAL: UploadRefusal = _no_refusal

# The ordinary upload widget: the change listener keeps the files,
# then replaces the input with a fresh one. The fresh input is built
# from the old one's attributes, not cloned: Chromium's clone of a
# file input carries the files along.
_WIDGET = """() => {
  const input = document.querySelector('input[type=file]');
  input.addEventListener('change', () => {
    window.got = [...input.files].map((f) => f.name + ':' + f.size).join(',');
    const fresh = document.createElement('input');
    for (const attribute of input.attributes) {
      fresh.setAttribute(attribute.name, attribute.value);
    }
    input.replaceWith(fresh);
  });
}"""


async def _widget_upload(tmp_path: Path, chooser_path: bool) -> None:
    """Upload to a widget that takes the files and replaces its
    input, on the ref path or the chooser path; the page has the
    file and the result is a success."""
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
        inner = await inner_frame(page)
        await inner.evaluate(_WIDGET)
        if chooser_path:
            await inner.evaluate("document.querySelector('input[type=file]').click()")
            async with asyncio.timeout(10):
                while service.view(ask_risky.run_id).chooser() is None:
                    await asyncio.sleep(0.05)
            arguments: JsonObject = {"files": [str(notes)]}
        else:
            arguments = {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
        asking = await approved_upload(fixture, files.upload(ask_risky, arguments))
        result = await asyncio.wait_for(asking, 15)
        assert not result.is_error, result.text
        assert await inner.evaluate("window.got") == "notes.txt:17"
        # The visible input is the widget's fresh input, with no
        # files; the page took them in its change listener.
        visible_files = await inner.evaluate(
            "document.querySelector('input[type=file]').files.length"
        )
        assert visible_files == 0
        await look_eventually(service, ask_risky.run_id, "notes.txt:17")
    finally:
        await service.close()
        inner_server.shutdown()
        outer_server.shutdown()


def test_a_widget_that_replaces_its_input_after_taking_the_files_succeeds(
    tmp_path: Path,
) -> None:
    """A change listener that keeps the files and then replaces
    the input is a correct success on the ref path: the record
    read the input in the page when the files were given."""
    asyncio.run(_widget_upload(tmp_path, False))


def test_a_widget_chooser_that_replaces_its_input_succeeds(tmp_path: Path) -> None:
    """The same widget on the chooser path: the chooser element
    carries the same record, so the answer is a success."""
    asyncio.run(_widget_upload(tmp_path, True))


async def _fill_on_page(handle: ElementHandle) -> Exception | None:
    try:
        await FileInputs(5000).fill_file_input(handle, _PAYLOAD, _NO_REFUSAL)
    except Exception as error:
        return error
    return None


_CASES: list[tuple[str, str, str]] = [
    (
        "delegated",
        """<input type=file id=f><script>
          document.addEventListener('change', (e) => {
            window.got = e.target.files[0].name; e.target.remove();
          });
        </script>""",
        "success",
    ),
    (
        "document-capture",
        """<input type=file id=f><script>
          document.addEventListener('input', (e) => {
            window.got = e.target.files[0].name; e.target.remove();
          }, true);
        </script>""",
        "success",
    ),
    (
        "stopped",
        """<div><input type=file id=f></div><script>
          document.addEventListener('input', (e) => e.stopPropagation(), true);
          document.getElementById('f').addEventListener('change', (e) => {
            window.got = e.target.files[0].name;
          });
        </script>""",
        "unconfirmed",
    ),
    (
        "earlier-bubble-stop",
        """<input type=file id=f><script>
          const f = document.getElementById('f');
          f.addEventListener('input', (e) => e.stopImmediatePropagation());
          f.addEventListener('change', (e) => { window.got = e.target.files[0].name; });
        </script>""",
        "success",
    ),
    (
        "second-input-after-removal",
        """<input type=file id=f><script>
          document.getElementById('f').addEventListener('change', (e) => {
            window.got = e.target.files[0].name; e.target.remove();
            e.target.dispatchEvent(new Event('input', {bubbles: true, composed: true}));
          });
        </script>""",
        "success",
    ),
]


@pytest.mark.parametrize(("name", "body", "expected"), _CASES)
def test_the_record_reads_the_page_shape(name: str, body: str, expected: str) -> None:
    """A delegated listener that removes the input and a document
    capture listener that removes it before the target phase both
    read as success, because the record was taken at the moment
    the files were given. An ancestor capture listener that stops
    the event before the record's listener leaves no record, so
    the result is unconfirmed even though the page has the file.
    An earlier bubble listener on the input that stops the event
    there does not: the record's capture listener runs first. A
    second ``input`` event on the removed input changes nothing:
    the record is taken once."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(f"<html><body>{body}</body></html>")
                handle = await page.query_selector("#f")
                assert handle is not None
                error = await _fill_on_page(handle)
                assert await page.evaluate("window.got ?? null") == "notes.txt", name
                if expected == "success":
                    assert error is None, (name, error)
                else:
                    assert isinstance(error, UploadUnconfirmedError), (name, error)
            finally:
                await browser.close()

    asyncio.run(run())


def test_an_input_in_a_closed_shadow_root_succeeds() -> None:
    """The record's composed path reaches the window through a
    closed shadow root, so the fill reads as a success."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(
                    "<html><body><div id=host></div><script>"
                    "const root = document.getElementById('host')"
                    ".attachShadow({mode: 'closed'});"
                    "root.innerHTML = '<input type=file id=f>';"
                    "window.inner = root.getElementById('f');"
                    "window.inner.addEventListener('change', () => {"
                    " window.got = window.inner.files[0].name; });"
                    "</script></body></html>"
                )
                handle = (await page.evaluate_handle("() => window.inner")).as_element()
                assert handle is not None
                error = await _fill_on_page(handle)
                assert error is None, error
                assert await page.evaluate("window.got ?? null") == "notes.txt"
            finally:
                await browser.close()

    asyncio.run(run())


def test_an_input_in_an_iframe_succeeds() -> None:
    """The record reads the input's own window inside an iframe,
    so the fill reads as a success."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(
                    "<html><body><iframe id=fr srcdoc='<input type=file id=f>'></iframe>"
                    "</body></html>"
                )
                frame = page.frames[1]
                await frame.wait_for_selector("#f")
                handle = await frame.query_selector("#f")
                assert handle is not None
                error = await _fill_on_page(handle)
                assert error is None, error
                files = await frame.evaluate("document.getElementById('f').files.length")
                assert files == 1
            finally:
                await browser.close()

    asyncio.run(run())
