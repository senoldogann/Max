"""Integration tests: step checks, uploads by ref, element screenshots and background tabs.

Task 327. Bundled Chromium, headless, against local fixture pages, with the
real approval gate, broker and policy store.
"""

import asyncio
import re
import struct
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from support.policy_fixture import PolicyFixture

_FORM = """<!doctype html><title>Form</title>
<input aria-label="Email">
<select aria-label="Size"><option>Small</option><option>Large</option></select>
<button onclick="out.textContent = 'Saved'; document.title = 'Done'">Save</button>
<p id="out">Unsaved</p>
<div style="width: 120px; height: 60px; background: teal" role="img" aria-label="Chart"></div>
<label>Attachment <input type="file" id="attachment" multiple
  onchange="chosen.textContent = [...this.files].map((f) => f.name + ':' + f.size).join(',')">
</label>
<div id="chosen">nothing chosen</div>"""


def _ref(view: str, role: str, name: str) -> str:
    match = re.search(rf'- {role} "{re.escape(name)}"[^\n]*?\[ref=((?:f\d+)?e\d+)\]', view)
    assert match is not None, f"no {role} {name!r} in view:\n{view}"
    return match.group(1)


def _service(tmp_path: Path) -> BrowserService:
    config = BrowserConfig(tmp_path / "profile", tmp_path / "runs", channel=None, headless=True)
    return BrowserService(config, None, HANDOFF_KEEP_SECONDS)


def _png_size(png: bytes) -> tuple[int, int]:
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", png[16:24])
    return width, height


async def _open(service: BrowserService, run: RunContext, page: Path) -> str:
    await service.session()
    return await service.view(run.run_id).navigate(page.as_uri())


def test_a_click_type_and_select_report_what_changed(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, page)
            email = _ref(view, "textbox", "Email")
            typed = await tools.act(
                full_auto, {"steps": [{"action": "type", "ref": email, "text": "a@b.test"}]}
            )
            assert not typed.is_error, typed.text
            assert "# step check since the last view:" in typed.text
            assert f'focus changed: none -> textbox "Email" [ref={email}]' in typed.text
            assert '+ textbox "Email": a@b.test' in typed.text
            size = _ref(view, "combobox", "Size")
            chosen = await tools.act(
                full_auto, {"steps": [{"action": "select", "ref": size, "option": "Large"}]}
            )
            assert "# step check since the last view:" in chosen.text
            assert f'combobox "Size" [ref={size}]' in chosen.text
            looked = (await tools.look(full_auto, {})).text
            clicked = await tools.act(
                full_auto, {"steps": [{"action": "click", "ref": _ref(looked, "button", "Save")}]}
            )
            assert "title changed: Form -> Done" in clicked.text
            assert "+ paragraph: Saved" in clicked.text
            assert "- paragraph: Unsaved" in clicked.text
            # The check is page text: it sits inside its own untrusted fence.
            fenced = re.search(r"<web_content [^>]*>\n# step check", clicked.text)
            assert fenced is not None
            # A scroll is not checked.
            scrolled = await tools.act(
                full_auto, {"steps": [{"action": "scroll", "scroll_x": 0, "scroll_y": 10}]}
            )
            assert "# step check" not in scrolled.text
        finally:
            await service.close()

    asyncio.run(run())


def test_an_upload_by_ref_takes_owner_downloads_and_refuses_hidden_data_and_links(
    tmp_path: Path,
) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools(service, fixture.gate, tmp_path, tmp_path / "data")
        owner_downloads = tmp_path / "Downloads"
        owner_downloads.mkdir()
        (owner_downloads / "invoice.pdf").write_bytes(b"%PDF" + b"0" * 96)
        (owner_downloads / ".env").write_text("KEY=1")
        private = tmp_path / "Documents" / "taxes.pdf"
        private.parent.mkdir()
        private.write_text("private")
        (owner_downloads / "alias.pdf").symlink_to(private)
        data = tmp_path / "data"
        data.mkdir()
        (data / "maxd.sqlite3").write_text("db")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            attachment = _ref(view, "button", "Attachment")

            async def upload(path: str) -> str:
                result = await files.upload(ask_risky, {"files": [path], "ref": attachment})
                assert result.is_error, result.text
                return result.text

            assert "hidden" in await upload(str(owner_downloads / ".env"))
            assert "data folder" in await upload(str(data / "maxd.sqlite3"))
            assert "link" in await upload("~/Downloads/alias.pdf")
            assert (
                "Look again"
                in (
                    await files.upload(
                        ask_risky, {"files": ["~/Downloads/invoice.pdf"], "ref": "e999"}
                    )
                ).text
            )
            assert fixture.store.list(["pending", "allowed"], 10) == []
            # A file in the owner's Downloads goes without asking, straight into the input.
            sent = await files.upload(
                ask_risky, {"files": ["~/Downloads/invoice.pdf"], "ref": attachment}
            )
            assert not sent.is_error, sent.text
            assert fixture.store.list(["pending", "allowed"], 10) == []
            assert "invoice.pdf:100" in (await tools.look(ask_risky, {})).text
            # A ref that is not a file input is refused, with the way forward.
            looked = (await tools.look(ask_risky, {})).text
            wrong = await files.upload(
                ask_risky,
                {"files": ["~/Downloads/invoice.pdf"], "ref": _ref(looked, "button", "Save")},
            )
            assert wrong.is_error and "not a file input" in wrong.text
        finally:
            await service.close()

    asyncio.run(run())


def test_an_upload_from_elsewhere_still_asks_as_a_send(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await _open(service, ask_risky, page)
            arguments: JsonObject = {
                "files": [str(notes)],
                "ref": _ref(view, "button", "Attachment"),
            }
            asking = asyncio.create_task(files.upload(ask_risky, arguments))
            async with asyncio.timeout(5):
                while not (pending := fixture.store.list(["pending"], 10)):
                    await asyncio.sleep(0.01)
            [approval] = pending
            assert approval.tool == "browser_upload" and approval.category == "send"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert "notes.txt:17" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_screenshot_with_a_ref_is_cropped_to_the_element(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        files = BrowserFileTools(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await _open(service, full_auto, page)
            whole = await files.screenshot(full_auto, {})
            assert _png_size(whole.images[0].data) == (1280, 800)
            chart = await files.screenshot(full_auto, {"ref": _ref(view, "img", "Chart")})
            assert not chart.is_error, chart.text
            assert _png_size(chart.images[0].data) == (120, 60)
            assert "screenshot-2.png" in chart.text
            stale = await files.screenshot(full_auto, {"ref": "e999"})
            assert stale.is_error and stale.images == ()
        finally:
            await service.close()

    asyncio.run(run())


def test_each_run_opens_its_own_tab_behind_the_current_one(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = _service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        page = tmp_path / "form.html"
        page.write_text(_FORM)
        try:
            first, second = fixture.run("full_auto"), fixture.run("full_auto")
            await _open(service, first, page)
            view = await _open(service, second, page)
            session = await service.session()
            one, two = session.page_of(first.run_id), session.page_of(second.run_id)
            assert one is not None and two is not None and one is not two
            # The second run's tab works without being brought to the front.
            clicked = await tools.act(
                second, {"steps": [{"action": "click", "ref": _ref(view, "button", "Save")}]}
            )
            assert "+ paragraph: Saved" in clicked.text
            await service.close_run(second.run_id)
            assert two.is_closed() and not one.is_closed()
        finally:
            await service.close()

    asyncio.run(run())
