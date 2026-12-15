"""Integration tests: the in-page record an upload fill reads."""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import ElementHandle, FilePayload, JSHandle, async_playwright

from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver.inputs import FileInputs
from maxd.browser.driver.types import (
    UploadRefusal,
    UploadRefusedError,
    UploadReplacedError,
    UploadUnconfirmedError,
)
from support.browser_upload import approved_upload, inner_frame, look_eventually, notes_file
from support.browser_verify import make_service, ref, serve_pair, wait_attachment
from support.policy_fixture import PolicyFixture

_PAYLOAD: list[FilePayload] = [
    {"name": "notes.txt", "mimeType": "text/plain", "buffer": b"seventeen bytes!!"}
]
_TWO_FILES: list[FilePayload] = [
    {"name": name, "mimeType": "text/plain", "buffer": buffer}
    for name, buffer in [("a.txt", b"aaa"), ("b.txt", b"bbbbb")]
]


def _no_refusal() -> None:
    return None


_NO_REFUSAL: UploadRefusal = _no_refusal

# The ordinary upload widget: keeps the files, then replaces the
# input with a fresh one built from its attributes, not cloned.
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
    """Upload to the replacing widget; the page has the file."""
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
        inner = await inner_frame(page)
        await inner.evaluate(_WIDGET)
        if chooser_path:
            await inner.evaluate("document.querySelector('input[type=file]').click()")
            async with asyncio.timeout(10):
                while service.view(ask_risky.run_id, str).chooser() is None:
                    await asyncio.sleep(0.05)
            arguments: JsonObject = {"files": [str(notes)]}
        else:
            arguments = {"files": [str(notes)], "ref": ref(view, "button", "Attachment")}
        asking = await approved_upload(fixture, files.upload(ask_risky, arguments))
        result = await asyncio.wait_for(asking, 15)
        assert not result.is_error, result.text
        assert await inner.evaluate("window.got") == "notes.txt:17"
        # The visible input is the fresh one, with no files.
        assert await inner.evaluate("document.querySelector('input[type=file]').files.length") == 0
        await look_eventually(service, ask_risky.run_id, "notes.txt:17")
    finally:
        await service.close()
        inner_server.shutdown()
        outer_server.shutdown()


def test_a_widget_that_replaces_its_input_after_taking_the_files_succeeds(tmp_path: Path) -> None:
    """The replacing widget is a success on the ref path."""
    asyncio.run(_widget_upload(tmp_path, False))


def test_a_widget_chooser_that_replaces_its_input_succeeds(tmp_path: Path) -> None:
    """The same widget on the chooser path."""
    asyncio.run(_widget_upload(tmp_path, True))


async def _fill_on_page(handle: ElementHandle) -> Exception | None:
    try:
        await FileInputs(5000).fill_file_input(handle, _PAYLOAD, _NO_REFUSAL)
    except Exception as error:
        return error
    return None


class _PageActsAfterInstall(FileInputs):
    """A fill whose page acts between install and fill, exactly."""

    def __init__(self, script: str) -> None:
        super().__init__(5000)
        self._script = script

    async def _install_record(self, handle: ElementHandle, files: list[FilePayload]) -> JSHandle:
        record = await super()._install_record(handle, files)
        await handle.evaluate(self._script)
        return record


_OWN_INPUT = "node.dispatchEvent(new Event('input', {bubbles: true, composed: true}));"
_REPLACE = "const f = document.createElement('input'); f.type = 'file'; node.replaceWith(f);"


def _own_files(files: list[tuple[str, int]]) -> str:
    """Page script giving the input ``files`` itself, then dispatching."""
    made = "".join(
        f"transfer.items.add(new File(['x'.repeat({size})], '{name}'));" for name, size in files
    )
    return (
        "(node) => { const transfer = new DataTransfer();"
        + made
        + " node.files = transfer.files;"
        + _OWN_INPUT
        + " }"
    )


def _own_case(
    name: str,
    script: str,
    expected: str,
    *,
    prefill: bool = False,
    payload: list[FilePayload] = _PAYLOAD,
    visible: int = 0,
) -> tuple[str, str, bool, str, list[FilePayload], int]:
    return name, script, prefill, expected, payload, visible


def _then_replaced(script: str) -> str:
    return script.replace(" }", _REPLACE + " }")


# Swapping the second held file for a copy of itself, then replacing.
_COPY_SECOND = (
    "(node) => { const transfer = new DataTransfer();"
    " transfer.items.add(node.files[0]);"
    " transfer.items.add(new File([node.files[1]], node.files[1].name));"
    " node.files = transfer.files; " + _OWN_INPUT + _REPLACE + " }"
)
_CLEAR_VALUE = (
    "(node) => { document.addEventListener('input', () => { node.value = ''; }, {capture: true}); }"
)

_OWN_INPUT_CASES = [
    _own_case("own-input-then-replaced", f"(node) => {{ {_OWN_INPUT} {_REPLACE} }}", "replaced"),
    _own_case("own-input-then-fill", f"(node) => {{ {_OWN_INPUT} }}", "success", visible=1),
    _own_case("own-other-name", _then_replaced(_own_files([("other.txt", 17)])), "replaced"),
    _own_case("own-other-size", _then_replaced(_own_files([("notes.txt", 3)])), "replaced"),
    _own_case("own-two-files", _then_replaced(_own_files([("notes.txt", 17)] * 2)), "replaced"),
    _own_case(
        "same-files-replaced", f"(node) => {{ {_OWN_INPUT} {_REPLACE} }}", "replaced", prefill=True
    ),
    _own_case(
        "same-files-fill", f"(node) => {{ {_OWN_INPUT} }}", "success", prefill=True, visible=1
    ),
    # The order rule: the same two files reversed do not match.
    _own_case(
        "two-reversed",
        _then_replaced(_own_files([("b.txt", 5), ("a.txt", 3)])),
        "replaced",
        payload=_TWO_FILES,
    ),
    # Forgeable, pinned: a copy of a held file passes identity.
    _own_case("copy-of-second", _COPY_SECOND, "success", prefill=True, payload=_TWO_FILES),
    # Clearing the value during the fill leaves no record.
    _own_case("clear-value", _CLEAR_VALUE, "unconfirmed"),
]


def test_the_pages_own_input_event_does_not_take_the_record() -> None:
    """The record belongs to the fill's own event: name, size and
    count in order, not the file objects already held, keeping
    listening past the page's own events. Own event then replace
    reads as replaced; the copy shape is forgeable, pinned as a
    success; clearing the value leaves no record, so unconfirmed."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                for name, script, prefill, expected, payload, visible_count in _OWN_INPUT_CASES:
                    page = await browser.new_page()
                    await page.set_content(
                        "<html><body><input type=file id=f multiple></body></html>"
                    )
                    handle = await page.query_selector("#f")
                    assert handle is not None
                    if prefill:
                        await handle.set_input_files(payload)
                    error: Exception | None = None
                    try:
                        await _PageActsAfterInstall(script).fill_file_input(
                            handle, payload, _NO_REFUSAL
                        )
                    except Exception as raised:
                        error = raised
                    if expected == "success":
                        assert error is None, (name, error)
                    elif expected == "unconfirmed":
                        assert isinstance(error, UploadUnconfirmedError), (name, error)
                    else:
                        assert isinstance(error, UploadReplacedError), (name, error)
                    visible = await page.evaluate("document.querySelector('input').files.length")
                    assert visible == visible_count, name
                    await page.close()
            finally:
                await browser.close()

    asyncio.run(run())


def test_a_record_that_never_matches_leaves_no_listener() -> None:
    """Three uploads that do not match (two refused, one whose
    event the page stops) leave no ``input`` listener: the read
    removes it, and disposing removes it when the read is skipped."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content("<html><body><input type=file id=f></body></html>")
                handle = await page.query_selector("#f")
                assert handle is not None
                for _ in range(2):
                    with pytest.raises(UploadRefusedError):
                        await FileInputs(5000).fill_file_input(
                            handle, _PAYLOAD, lambda: "The owner took over this run."
                        )
                await page.evaluate(
                    "document.addEventListener('input', (e) => e.stopPropagation(), true)"
                )
                with pytest.raises(UploadUnconfirmedError):
                    await FileInputs(5000).fill_file_input(handle, _PAYLOAD, _NO_REFUSAL)
                cdp = await page.context.new_cdp_session(page)
                send = cast(Callable[..., Awaitable[dict[str, object]]], cdp.send)
                evaluated = await send(
                    "Runtime.evaluate",
                    {"expression": "document.querySelector('#f')", "returnByValue": False},
                )
                result = cast(dict[str, object], evaluated["result"])
                listeners = await send(
                    "DOMDebugger.getEventListeners", {"objectId": result["objectId"]}
                )
                found = cast(list[dict[str, object]], listeners["listeners"])
                assert [item for item in found if item["type"] == "input"] == []
            finally:
                await browser.close()

    asyncio.run(run())


def _page(script: str) -> str:
    return f"<input type=file id=f><script>{script}</script>"


_GOT = "window.got = e.target.files[0].name;"
_CASES: list[tuple[str, str, str]] = [
    (
        "delegated",
        _page(f"document.addEventListener('change', (e) => {{ {_GOT} e.target.remove(); }});"),
        "success",
    ),
    (
        "document-capture",
        _page(f"document.addEventListener('input', (e) => {{ {_GOT} e.target.remove(); }}, true);"),
        "success",
    ),
    (
        "stopped",
        "<div>"
        + _page(
            "document.addEventListener('input', (e) => e.stopPropagation(), true);"
            f" document.getElementById('f').addEventListener('change', (e) => {{ {_GOT} }});"
        )
        + "</div>",
        "unconfirmed",
    ),
    (
        "earlier-bubble-stop",
        _page(
            "const f = document.getElementById('f');"
            " f.addEventListener('input', (e) => e.stopImmediatePropagation());"
            f" f.addEventListener('change', (e) => {{ {_GOT} }});"
        ),
        "success",
    ),
    (
        "second-input-after-removal",
        _page(
            "document.getElementById('f').addEventListener('change', (e) => {"
            f" {_GOT} e.target.remove();"
            " e.target.dispatchEvent(new Event('input', {bubbles: true, composed: true})); });"
        ),
        "success",
    ),
]


@pytest.mark.parametrize(("name", "body", "expected"), _CASES)
def test_the_record_reads_the_page_shape(name: str, body: str, expected: str) -> None:
    """Removing the input after the files are given reads as
    success; stopping the event before the record's listener
    leaves no record, so unconfirmed; a second event on the
    removed input changes nothing."""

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
    """The composed path reaches the window through a shadow root."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content(
                    "<html><body><div id=host></div><script>"
                    "const root = document.getElementById('host').attachShadow({mode: 'closed'});"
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
    """The record reads the input's own window in an iframe."""

    async def run() -> None:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                page = await browser.new_page()
                await page.set_content("<iframe srcdoc='<input type=file id=f>'></iframe>")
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
