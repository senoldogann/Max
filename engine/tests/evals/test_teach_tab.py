"""A lesson observes only genuine steps in its own local fixture tab (task 551)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest
from playwright.async_api import Page, async_playwright

from maxd.browser.replay_locator import locator_index, locator_key
from maxd.browser.teach_recording import TeachDraft, TeachIssue
from maxd.browser.teach_tab import TeachTab
from support.evals.site import SitePage, SiteRecorded, SiteTask, serve_site
from support.waits import HANG_GUARD_SECONDS

_SITE = SiteTask(
    id="teach-fixture",
    goal="",
    endpoints=(),
    expect=SiteRecorded("/nothing", 0, {}),
    pages=(
        SitePage(
            "/form",
            """
<!doctype html><title>Fixture</title>
<main>
  <button type="button">Continue</button>
  <label>Name <input type="text"></label>
  <label>Private fixture <input type="password"></label>
  <label><span>Card number</span> <input type="text"></label>
  <label>Comments <textarea>secret is literal fixture text here</textarea></label>
  <input type="text" aria-label="Passcode">
  <input type="text" placeholder="One-time code">
  <input type="text" aria-label="Masked fixture" style="-webkit-text-security:disc">
</main>
<section>
  <div id="custom" tabindex="0">Custom control</div>
  <div id="widget"></div>
</section>
<script>
  const marker = document.getElementById("custom");
  marker.addEventListener("click", () => { marker.dataset.activated = "yes"; });
  document.addEventListener("click", event => {
    if (event.target === marker) {
      marker.dataset.recording = String(!!document.querySelector("max-browser-lesson"));
    }
  }, true);
  const input = document.createElement("input");
  input.setAttribute("aria-label", "Fixture note");
  document.getElementById("widget").attachShadow({mode: "open"}).append(input);
</script>
""",
        ),
    ),
)


def test_same_tab_records_exact_targets_but_not_synthetic_clicks() -> None:
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS), async_playwright() as pw:
                browser = await pw.chromium.launch()
                try:
                    context = await browser.new_context()
                    page = await context.new_page()
                    other = await context.new_page()
                    draft = TeachDraft()
                    changed = asyncio.Event()
                    tab = TeachTab(
                        page, await context.new_cdp_session(page), draft, changed.set, frozenset()
                    )
                    await tab.start()
                    try:
                        await page.goto(site.address + "/form")
                        await page.locator("max-browser-lesson").wait_for(state="attached")
                        binding = await page.evaluate("typeof globalThis.__maxTeachReport")
                        assert binding == "undefined"
                        await other.goto(site.address + "/form")
                        await other.get_by_role("button").click()
                        await page.get_by_role("button").dispatch_event("click")
                        assert draft.step_count == 0
                        refs = locator_index(await page.aria_snapshot(mode="ai"))
                        expected = {target.name: locator_key(target) for target in refs.values()}
                        changed.clear()
                        await page.get_by_role("button").click()
                        await changed.wait()
                        assert draft.step_count == 1
                        await tab.finish()
                        draft.stop()
                        recipe = draft.recipe
                        assert recipe is not None
                        assert [batch.steps[0].target for batch in recipe.batches] == [
                            expected["Continue"],
                        ]
                    finally:
                        await tab.close()
                finally:
                    await browser.close()

        asyncio.run(scenario())


@pytest.mark.parametrize(
    ("target", "issue"),
    [
        ("input[type=password]", TeachIssue.SENSITIVE),
        ("label:has-text('Card number') input", TeachIssue.SENSITIVE),
        ("input[aria-label=Passcode]", TeachIssue.SENSITIVE),
        ("input[placeholder]", TeachIssue.SENSITIVE),
        ("input[aria-label='Masked fixture']", TeachIssue.SENSITIVE),
        ("textarea", TeachIssue.AMBIGUOUS),
        ("label:has-text('Name') input", TeachIssue.AMBIGUOUS),
        ("label:has-text('Name')", TeachIssue.AMBIGUOUS),
    ],
)
def test_field_or_label_is_not_teachable(target: str, issue: TeachIssue) -> None:
    """review-475 D1-D2, D4-D5: fields and label indirection discard the recipe."""
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS), async_playwright() as pw:
                browser = await pw.chromium.launch()
                try:
                    context = await browser.new_context()
                    page = await context.new_page()
                    draft = TeachDraft()
                    changed = asyncio.Event()
                    tab = TeachTab(
                        page, await context.new_cdp_session(page), draft, changed.set, frozenset()
                    )
                    await tab.start()
                    try:
                        await page.goto(site.address + "/form")
                        await page.locator("max-browser-lesson").wait_for(state="attached")
                        changed.clear()
                        await page.get_by_role("button").click()
                        await changed.wait()
                        assert draft.step_count == 1
                        changed.clear()
                        await page.locator(target).click(position={"x": 4, "y": 4})
                        await page.locator("max-browser-lesson").wait_for(
                            state="detached", timeout=2500
                        )
                        assert draft.issue is issue
                        assert draft.recipe is None
                        assert draft.step_count == 0
                    finally:
                        await tab.close()
                finally:
                    await browser.close()

        asyncio.run(scenario())


def test_added_frame_stops_observation_and_drops_the_prefix() -> None:
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS), async_playwright() as pw:
                browser = await pw.chromium.launch()
                try:
                    context = await browser.new_context()
                    page = await context.new_page()
                    draft = TeachDraft()
                    changed = asyncio.Event()
                    tab = TeachTab(
                        page, await context.new_cdp_session(page), draft, changed.set, frozenset()
                    )
                    await tab.start()
                    try:
                        await page.goto(site.address + "/form")
                        await page.locator("max-browser-lesson").wait_for(state="attached")
                        changed.clear()
                        await page.get_by_role("button").click()
                        await changed.wait()
                        assert draft.step_count == 1
                        changed.clear()
                        await page.evaluate(
                            "document.body.append(document.createElement('iframe'))"
                        )
                        await changed.wait()
                        assert draft.issue is TeachIssue.FRAME
                        assert draft.step_count == 0
                        await tab.finish()
                        assert await page.locator("max-browser-lesson").count() == 0
                    finally:
                        await tab.close()
                finally:
                    await browser.close()

        asyncio.run(scenario())


@asynccontextmanager
async def _armed_with_click(url: str) -> AsyncGenerator[tuple[Page, TeachDraft]]:
    async with asyncio.timeout(HANG_GUARD_SECONDS), async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            context = await browser.new_context()
            page = await context.new_page()
            draft = TeachDraft()
            changed = asyncio.Event()
            tab = TeachTab(
                page, await context.new_cdp_session(page), draft, changed.set, frozenset()
            )
            await tab.start()
            try:
                await page.goto(url)
                await page.locator("max-browser-lesson").wait_for(state="attached")
                changed.clear()
                await page.get_by_role("button", name="Continue").click()
                await changed.wait()
                assert draft.step_count == 1
                yield page, draft
                await tab.finish()
                draft.stop()
                assert draft.issue is TeachIssue.AMBIGUOUS
                assert draft.recipe is None
                assert draft.step_count == 0
            finally:
                await tab.close()
        finally:
            await browser.close()


def test_keyboard_activation_is_not_recorded_as_a_pointer_click() -> None:
    """review-475-r2 F1: real keyboard activation is outside click-only lessons."""
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with _armed_with_click(site.address + "/form") as (page, _):
                await page.get_by_role("button", name="Continue").press("Enter")

        asyncio.run(scenario())


@pytest.mark.parametrize("target", ["input[type=text]", "#widget input"])
def test_editing_text_without_clicking_stops_the_lesson(target: str) -> None:
    """review-475-r2 F2/N1: real text input is unsupported, including in a component."""
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with _armed_with_click(site.address + "/form") as (page, _):
                await page.locator(target).first.fill("fixture")

        asyncio.run(scenario())


def test_key_in_focused_field_stops_before_a_text_edit() -> None:
    """review-475-r2 N1: a genuine key event in a field ends the lesson."""
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with _armed_with_click(site.address + "/form") as (page, _):
                await page.locator("input[type=text]").first.press("ArrowRight")

        asyncio.run(scenario())


def test_unknown_control_stops_before_document_capture_handles_click() -> None:
    """review-475-r2 F3/N1: a custom control isn't dropped; window capture acts first."""
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with _armed_with_click(site.address + "/form") as (page, _):
                marker = page.locator("#custom")
                await marker.click()
                assert await marker.get_attribute("data-activated") == "yes"
                assert await marker.get_attribute("data-recording") == "false"

        asyncio.run(scenario())
