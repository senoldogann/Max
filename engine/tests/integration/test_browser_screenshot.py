"""Integration tests: element screenshots (task 327) and ref marks (task 559).

Bundled Chromium, headless, against local fixture pages, with the real
approval gate, broker and policy store. Split from
test_browser_verify_upload.py by topic; shared helpers live in
support.browser_verify."""

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import Page

from maxd.agent.tools.browser_files import BrowserFileTools
from support.browser_verify import FORM, TALL, make_service, open_page, png_size, ref
from support.policy_fixture import PolicyFixture


def test_a_screenshot_with_a_ref_is_cropped_to_the_element(tmp_path: Path) -> None:
    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            full_auto = fixture.run("full_auto")
            view = await open_page(service, full_auto, page)
            whole = await files.screenshot(full_auto, {})
            assert png_size(whole.images[0].data) == (1280, 800)
            chart = await files.screenshot(full_auto, {"ref": ref(view, "img", "Chart")})
            assert not chart.is_error, chart.text
            assert png_size(chart.images[0].data) == (120, 60)
            assert "screenshot-2.png" in chart.text
            stale = await files.screenshot(full_auto, {"ref": "e999"})
            assert stale.is_error and stale.images == ()
        finally:
            await service.close()

    asyncio.run(run())


def test_a_tall_element_screenshot_is_clipped_to_the_viewport(tmp_path: Path) -> None:
    """A 5000 px tall element is shot as its visible part only (task 327)."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "tall.html"
        page.write_text(TALL)
        try:
            full_auto = fixture.run("full_auto")
            view = await open_page(service, full_auto, page)
            shot = await files.screenshot(full_auto, {"ref": ref(view, "img", "Tall")})
            assert not shot.is_error, shot.text
            assert png_size(shot.images[0].data) == (120, 800)
        finally:
            await service.close()

    asyncio.run(run())


def test_an_element_screenshot_ignores_a_redefined_viewport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bug (task 327 review): with no Playwright viewport (headed
    Chrome, simulated here) the clip size came from window.innerWidth in
    the page's own world, which the page can redefine. CDP layout metrics
    give the tab's real size."""
    monkeypatch.setattr(Page, "viewport_size", property(lambda self: None))

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "tall.html"
        page.write_text(
            "<!doctype html><title>Tall</title><script>"
            "Object.defineProperty(window, 'innerWidth', {get: () => 10});"
            "Object.defineProperty(window, 'innerHeight', {get: () => 10});"
            "</script>"
            '<div style="width: 120px; height: 5000px; background: teal" '
            'role="img" aria-label="Tall"></div>'
        )
        try:
            full_auto = fixture.run("full_auto")
            view = await open_page(service, full_auto, page)
            shot = await files.screenshot(full_auto, {"ref": ref(view, "img", "Tall")})
            assert not shot.is_error, shot.text
            assert png_size(shot.images[0].data) == (120, 800)
        finally:
            await service.close()

    asyncio.run(run())


def test_a_whole_tab_screenshot_carries_ref_marks_and_leaves_no_overlay(tmp_path: Path) -> None:
    """Task 559: the model's picture is badged; the page is left as it was."""

    async def run() -> None:
        fixture = PolicyFixture(tmp_path, 3)
        service = make_service(tmp_path)
        files = BrowserFileTools.on_this_mac(service, fixture.gate, tmp_path, tmp_path / "data")
        page = tmp_path / "form.html"
        page.write_text(FORM)
        try:
            full_auto = fixture.run("full_auto")
            await open_page(service, full_auto, page)
            marked = await files.screenshot(full_auto, {})
            assert not marked.is_error, marked.text
            session = await service.session()
            plain = await session.on_page(full_auto.run_id, session.files.screenshot)
            assert marked.images[0].data != plain
            overlay = await session.on_page(
                full_auto.run_id,
                lambda tab: tab.evaluate("() => document.getElementById('max-ref-marks')"),
            )
            assert overlay is None
        finally:
            await service.close()

    asyncio.run(run())
