"""Integration tests: uploads by ref and the approval gate (task 327).

Bundled Chromium, headless, against local fixture pages, with the real
approval gate, broker and policy store. Split from
test_browser_verify_upload.py by topic; shared helpers live in
support.browser_verify."""

import asyncio
from pathlib import Path

from maxd.agent.tools.browser import BrowserTools
from maxd.agent.tools.browser_files import BrowserFileTools
from maxd.agent.tools.registry import JsonObject
from support.browser_verify import FORM, make_service, open_page, ref, wait_pending
from support.policy_fixture import PolicyFixture


def test_an_upload_by_ref_asks_for_owner_downloads_and_refuses_hidden_data_and_links(
    tmp_path: Path,
) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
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
        page.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, page)
            attachment = ref(view, "button", "Attachment")

            async def upload(path: str) -> str:
                result = await files.upload(ask_risky, {"files": [path], "ref": attachment})
                assert result.is_error, result.text
                return result.text

            assert "hidden" in await upload(str(owner_downloads / ".env"))
            assert "data folder" in await upload(str(data / "maxd.sqlite3"))
            # A link is judged by its target (task 327): the alias names a file in
            # ~/Documents, so it asks as a send, and the card shows the target.
            # A denied send sticks for the run, so the rest runs on a second run.
            asking_alias = asyncio.create_task(
                files.upload(ask_risky, {"files": ["~/Downloads/alias.pdf"], "ref": attachment})
            )
            alias_approval = await wait_pending(fixture)
            assert alias_approval.category == "send"
            alias_rows = {row.label: row.value for row in alias_approval.details}
            assert alias_rows["Files"] == f"{private} (7 bytes)"
            assert (
                fixture.broker.decide(alias_approval.id, False, fixture.device_id, None) is not None
            )
            denied = await asking_alias
            assert denied.is_error and "did not approve" in denied.text
            assert (
                "Look again"
                in (
                    await files.upload(
                        ask_risky, {"files": ["~/Downloads/invoice.pdf"], "ref": "e999"}
                    )
                ).text
            )
            assert fixture.store.list(["pending", "allowed"], 10) == []
            # A file in the owner's Downloads is a send now (task 327): it asks,
            # and the card names its whole resolved path and its size.
            second = fixture.run("ask_risky")
            second_view = await open_page(service, second, page)
            second_attachment = ref(second_view, "button", "Attachment")
            asking = asyncio.create_task(
                files.upload(
                    second, {"files": ["~/Downloads/invoice.pdf"], "ref": second_attachment}
                )
            )
            approval = await wait_pending(fixture)
            assert approval.tool == "browser_upload" and approval.category == "send"
            rows = {row.label: row.value for row in approval.details}
            assert rows["Files"] == f"{owner_downloads / 'invoice.pdf'} (100 bytes)"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert fixture.store.list(["pending"], 10) == []
            assert "invoice.pdf:100" in (await tools.look(second, {})).text
            # A ref that is not a file input is refused, with the way forward.
            looked = (await tools.look(second, {})).text
            wrong_task = asyncio.create_task(
                files.upload(
                    second,
                    {
                        "files": ["~/Downloads/invoice.pdf"],
                        "ref": ref(looked, "button", "Save"),
                    },
                )
            )
            wrong_approval = await wait_pending(fixture)
            assert (
                fixture.broker.decide(wrong_approval.id, True, fixture.device_id, None) is not None
            )
            wrong = await wrong_task
            assert wrong.is_error and "not a file input" in wrong.text
        finally:
            await service.close()

    asyncio.run(run())


def test_an_upload_from_elsewhere_still_asks_as_a_send(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, page)
            arguments: JsonObject = {
                "files": [str(notes)],
                "ref": ref(view, "button", "Attachment"),
            }
            asking = asyncio.create_task(files.upload(ask_risky, arguments))
            approval = await wait_pending(fixture)
            assert approval.tool == "browser_upload" and approval.category == "send"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert "notes.txt:17" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_an_upload_from_elsewhere_asks_in_full_auto_too(tmp_path: Path) -> None:
    """A file the run did not download itself always asks, Full Auto included (task 327)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await open_page(service, full_auto, page)
            asking = asyncio.create_task(
                files.upload(
                    full_auto,
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                )
            )
            approval = await wait_pending(fixture)
            assert approval.tool == "browser_upload" and approval.category == "send"
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            sent = await asking
            assert not sent.is_error, sent.text
            assert "notes.txt:17" in (await tools.look(full_auto, {})).text
        finally:
            await service.close()

    asyncio.run(run())


def test_a_ref_upload_after_a_self_navigation_is_refused(tmp_path: Path) -> None:
    """The page navigates itself while the owner decides (task 327): the ref still
    resolves on the new page, but the upload is refused and nothing is sent."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 5)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        notes = tmp_path / "Documents" / "notes.txt"
        notes.parent.mkdir()
        notes.write_text("owner's own notes")
        form = tmp_path / "form.html"
        form.write_text(FORM)
        same = tmp_path / "same.html"
        same.write_text(FORM)
        try:
            ask_risky = fixture.run("ask_risky")
            view = await open_page(service, ask_risky, form)
            asking = asyncio.create_task(
                files.upload(
                    ask_risky,
                    {"files": [str(notes)], "ref": ref(view, "button", "Attachment")},
                )
            )
            approval = await wait_pending(fixture)
            assert approval.category == "send"
            session = await service.session()
            page = session.page_of(ask_risky.run_id)
            assert page is not None
            await page.evaluate(f"location.href = '{same.as_uri()}'")
            await page.wait_for_url(same.as_uri(), timeout=5000)
            assert fixture.broker.decide(approval.id, True, fixture.device_id, None) is not None
            refused = await asking
            assert refused.is_error and "changed while waiting" in refused.text
            assert "nothing chosen" in (await tools.look(ask_risky, {})).text
        finally:
            await service.close()

    asyncio.run(run())
