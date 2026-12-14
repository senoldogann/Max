"""A lesson observes only genuine steps in its own local fixture tab (task 551)."""

import asyncio

from playwright.async_api import async_playwright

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
</main>
""",
        ),
    ),
)


def test_same_tab_records_exact_targets_but_not_typed_values_or_synthetic_clicks() -> None:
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
                    tab = TeachTab(page, await context.new_cdp_session(page), draft, changed.set)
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
                        changed.clear()
                        await page.get_by_label("Name", exact=True).fill("unrecorded fixture text")
                        await page.get_by_label("Name", exact=True).blur()
                        await changed.wait()
                        assert draft.step_count == 2
                        await tab.close()
                        draft.stop()
                        recipe = draft.recipe
                        assert recipe is not None
                        assert [batch.steps[0].target for batch in recipe.batches] == [
                            expected["Continue"],
                            expected["Name"],
                        ]
                        assert "unrecorded fixture text" not in recipe.model_dump_json()
                    finally:
                        await tab.close()
                finally:
                    await browser.close()

        asyncio.run(scenario())


def test_sensitive_field_halts_and_discards_the_prefix() -> None:
    with serve_site(_SITE) as site:

        async def scenario() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS), async_playwright() as pw:
                browser = await pw.chromium.launch()
                try:
                    context = await browser.new_context()
                    page = await context.new_page()
                    draft = TeachDraft()
                    changed = asyncio.Event()
                    tab = TeachTab(page, await context.new_cdp_session(page), draft, changed.set)
                    await tab.start()
                    try:
                        await page.goto(site.address + "/form")
                        await page.locator("max-browser-lesson").wait_for(state="attached")
                        changed.clear()
                        await page.get_by_label("Private fixture").click()
                        await changed.wait()
                        assert draft.issue is TeachIssue.SENSITIVE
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
                    tab = TeachTab(page, await context.new_cdp_session(page), draft, changed.set)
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
