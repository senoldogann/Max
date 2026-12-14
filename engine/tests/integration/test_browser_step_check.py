"""Integration tests: step checks and background tabs (task 327).

Bundled Chromium, headless, against local fixture pages, with the real
approval gate, broker and policy store. Split from
test_browser_verify_upload.py by topic; shared helpers live in
support.browser_verify."""

import asyncio
import re
from pathlib import Path

import pytest
from playwright.async_api import BrowserContext, Page, async_playwright

from maxd.agent.tools.browser import BrowserTools
from maxd.browser.driver import BrowserDriverError
from maxd.browser.driver.read import open_background_page
from support.browser_verify import FORM, OTHER, chrome_targets, make_service, open_page, ref
from support.policy_fixture import PolicyFixture


def test_a_click_type_and_select_report_what_changed(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await open_page(service, full_auto, page)
            email = ref(view, "textbox", "Email")
            typed = await tools.act(
                full_auto, {"steps": [{"action": "type", "ref": email, "text": "a@b.test"}]}
            )
            assert not typed.is_error, typed.text
            assert "# step check since the last view:" in typed.text
            assert f'focus changed: none -> textbox "Email" [ref={email}]' in typed.text
            assert '+ textbox "Email": a@b.test' in typed.text
            size = ref(view, "combobox", "Size")
            chosen = await tools.act(
                full_auto, {"steps": [{"action": "select", "ref": size, "option": "Large"}]}
            )
            assert "# step check since the last view:" in chosen.text
            assert f'combobox "Size" [ref={size}]' in chosen.text
            looked = (await tools.look(full_auto, {})).text
            clicked = await tools.act(
                full_auto, {"steps": [{"action": "click", "ref": ref(looked, "button", "Save")}]}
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


def test_each_run_opens_its_own_tab_behind_the_current_one(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            first, second = fixture.run("full_auto"), fixture.run("full_auto")
            await open_page(service, first, page)
            view = await open_page(service, second, page)
            session = await service.session()
            one, two = session.page_of(first.run_id), session.page_of(second.run_id)
            assert one is not None and two is not None and one is not two
            # The second run's tab works without being brought to the front.
            clicked = await tools.act(
                second, {"steps": [{"action": "click", "ref": ref(view, "button", "Save")}]}
            )
            assert "+ paragraph: Saved" in clicked.text
            await service.close_run(second.run_id)
            assert two.is_closed() and not one.is_closed()
        finally:
            await service.close()

    asyncio.run(run())


def test_a_delayed_navigation_reads_as_no_change_yet(tmp_path: Path) -> None:
    """The settle window ends before a setTimeout navigation starts (task 327): the step
    check says "no change yet" and tells the model to look again before submitting again."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        tools = BrowserTools(service, fixture.gate)
        form = tmp_path / "form.html"
        form.write_text(FORM)
        other = tmp_path / "other.html"
        other.write_text(OTHER)
        try:
            full_auto = fixture.run("full_auto")
            view = await open_page(service, full_auto, form)
            clicked = await tools.act(
                full_auto, {"steps": [{"action": "click", "ref": ref(view, "button", "Go later")}]}
            )
            assert not clicked.is_error, clicked.text
            assert "visible text: no change yet" in clicked.text
            assert "look again before submitting again" in clicked.text
            async with asyncio.timeout(5):
                while "Other" not in (await tools.look(full_auto, {})).text:
                    await asyncio.sleep(0.05)
        finally:
            await service.close()

    asyncio.run(run())


def test_a_timed_out_background_open_closes_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A background open that times out leaves no tab behind (task 327)."""
    import maxd.browser.driver.read as read_mod

    original = read_mod._target_id  # pyright: ignore[reportPrivateUsage]

    async def slow_target_id(context: BrowserContext, page: Page) -> str:
        await asyncio.sleep(1)
        return await original(context, page)

    monkeypatch.setattr(read_mod, "_target_id", slow_target_id)

    async def run() -> None:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            context = await browser.new_context()
            try:
                before = await chrome_targets(browser)
                with pytest.raises(BrowserDriverError):
                    await open_background_page(context, 50)
                loop = asyncio.get_running_loop()
                deadline = loop.time() + 5
                while await chrome_targets(browser) != before and loop.time() < deadline:
                    await asyncio.sleep(0.02)
                assert await chrome_targets(browser) == before
            finally:
                await browser.close()

    asyncio.run(run())
