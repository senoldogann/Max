"""Integration tests: going back loads the page again, and links in an app's scroller (task 615).

Review 523 round 2, findings 2 and 4, on bundled headless Chromium, with the
two-host harness of ``support.browser_two_hosts``.
"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page, Response

from maxd.browser.cdp import cdp_on
from maxd.json_types import JsonObject
from support.browser_two_hosts import browser_tools, treat_v4_loopback_as_public, two_sites, until

#: Chromium's reason when ``--disable-back-forward-cache`` (a Playwright default) is on.
_OFF_BY_SWITCH = "BackForwardCacheDisabledByCommandLine"


@pytest.fixture(autouse=True)
def _loopback_v4_is_public(monkeypatch: pytest.MonkeyPatch) -> None:
    treat_v4_loopback_as_public(monkeypatch)


async def _cache_refusals(page: Page) -> list[str]:
    """Collect why Chromium did not restore a page from the back/forward cache."""
    reasons: list[str] = []
    cdp = await page.context.new_cdp_session(page)
    # Playwright types CDP params and results as unknown; Page.enable takes none.
    send = cast(Callable[[str], Awaitable[JsonObject]], cdp.send)
    await send("Page.enable")

    def not_used(event: JsonObject) -> None:
        explanations = event.get("notRestoredExplanations")
        for item in explanations if isinstance(explanations, list) else []:
            if isinstance(item, dict) and isinstance(reason := item.get("reason"), str):
                reasons.append(reason)

    cdp_on(cdp, "Page.backForwardCacheNotUsed", not_used)
    return reasons


def test_going_back_loads_the_page_again(tmp_path: Path) -> None:
    """Found in review 523 r2 (finding 4): the back/forward cache pin only checked that
    Max keeps Playwright's --disable-features default. A page restored from that cache
    brings no navigation response, so Max would keep the address of a page it left.
    Playwright turns the cache off with --disable-back-forward-cache, not through
    --disable-features; headless Chromium never restores from it anyway, so Chromium's
    own reason pins the switch."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/first"})
                page = await tools.page()
                await page.evaluate("window.stillHere = true")
                await tools.call("browser_navigate", {"url": f"{sites.public}/second"})
                refusals = await _cache_refusals(page)
                answered: list[Response] = []
                page.on("response", lambda response: answered.append(response))
                back = await tools.call("browser_history", {"forward": False})
                assert page.url == f"{sites.public}/first", back
                assert any(
                    response.url == f"{sites.public}/first"
                    and response.request.is_navigation_request()
                    for response in answered
                ), "going back brought no navigation response"
                assert await page.evaluate("window.stillHere === undefined"), (
                    "the page came back from the back/forward cache"
                )
                await until(lambda: bool(refusals), "Chromium's back/forward cache report")
                assert _OFF_BY_SWITCH in refusals, refusals

    asyncio.run(run())


def test_links_list_a_link_inside_an_app_scroller(tmp_path: Path) -> None:
    """Found in review 523 r2 (finding 2): with html and body clipped and the page
    scrolling inside <main>, a link 3000 px down the scroller was left out as hidden,
    though scrolling <main> reaches it; before the r1 fix it was listed [off view]."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/app"})
                listed = await tools.call("browser_links", {})
                assert "Top link" in listed
                assert "Inner scroller link" in listed, listed
                assert "[off view]" in listed
                assert "hidden links left out" not in listed, listed

    asyncio.run(run())
