"""Integration tests: a navigation that never commits keeps the page's served address (task 615).

Review 523 round 2, finding 1, on bundled headless Chromium. A tab shows the
router's page; then a window holding a reference to it sends it to a public
``/204`` or an attachment. Neither commits a document, so the tab still shows
the router's page, but Max took the public server of that response for the
page's own and read the router's page as public. The harness is
``support.browser_two_hosts``; the page's own scripts are triggered from the
test so nothing waits on a timer.
"""

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import Page, Response

from maxd.agent.tools.gate import ToolTarget
from support.browser_two_hosts import (
    SECRET,
    Sites,
    Tools,
    browser_tools,
    treat_v4_loopback_as_public,
    two_sites,
    until,
    until_pages,
)


@pytest.fixture(autouse=True)
def _loopback_v4_is_public(monkeypatch: pytest.MonkeyPatch) -> None:
    treat_v4_loopback_as_public(monkeypatch)


async def _other_tab(page: Page) -> Page:
    await until_pages(page, 2)
    return next(item for item in page.context.pages if item is not page)


async def _on_router(page: Page, sites: Sites) -> None:
    await until(lambda: page.url == f"{sites.router}/secret", "the tab reaching the router")
    await page.wait_for_load_state()


async def _send_nowhere(tab: Page, sender: Page, script: str, path: str) -> None:
    """Run ``script`` in ``sender`` and wait until ``tab`` got the answer to ``path``."""
    answered: list[Response] = []
    tab.on("response", lambda response: answered.append(response))
    await sender.evaluate(script)
    await until(
        lambda: any(response.url.endswith(path) for response in answered),
        f"the answer to {path}",
    )
    # The tab still shows the router's page: nothing committed.
    assert tab.url.endswith("/secret")


async def _popup_sent_nowhere(tools: Tools, sites: Sites, path: str) -> None:
    """The run's public page opens the router's page, then sends that popup to ``path``."""
    await tools.call("browser_navigate", {"url": f"{sites.public}/holder"})
    page = await tools.page()
    popup = await _other_tab(page)
    await _on_router(popup, sites)
    await _send_nowhere(popup, page, f"w.location = location.origin + '{path}'", path)


async def _run_tab_sent_nowhere(tools: Tools, sites: Sites, path: str) -> None:
    """A helper tab sends the run's own tab to the router, then to ``path``."""
    await tools.call("browser_navigate", {"url": f"{sites.public}/hijacked"})
    page = await tools.page()
    helper = await _other_tab(page)
    await _on_router(page, sites)
    await _send_nowhere(page, helper, f"opener.location = location.origin + '{path}'", path)


def _not_read_as_public(tools: Tools, tool: str, url: str, out: str) -> None:
    """The router's page is judged as local, or nothing of it comes back."""
    judged_tool, target = tools.gate.checks[-1]
    assert (judged_tool, target.url, target.action) == (tool, url, "look")
    assert target.local_network or SECRET not in out, (
        f"{tool} read the router's page while the gate judged it public: {out[:200]!r}"
    )


async def _switch_to_the_popup(tools: Tools, sites: Sites) -> None:
    listed = await tools.call("browser_tabs", {})
    assert "Router" not in listed, f"the tab list read the router's title: {listed!r}"
    assert f"- tab 2: (title not read: local network) -> {sites.router}/secret" in listed
    out = await tools.call("browser_tabs", {"action": "switch", "tab": 2})
    _not_read_as_public(tools, "browser_tabs", f"{sites.router}/secret", out)
    assert tools.gate.checks[-1][1] == ToolTarget(
        f"{sites.router}/secret", "look", local_network=True
    )


def test_a_popup_sent_to_a_204_still_reads_as_local(tmp_path: Path) -> None:
    """Found in review 523 r2: a public page opened the router's page in a popup, then
    sent the popup to a public 204. The tab list printed the router's title and switching
    to the tab read SECRET-ROUTER-ADMIN with the gate told the page was public."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await _popup_sent_nowhere(tools, sites, "/204")
                await _switch_to_the_popup(tools, sites)

    asyncio.run(run())


def test_a_popup_sent_to_a_download_still_reads_as_local(tmp_path: Path) -> None:
    """Found in review 523 r2: the same as the 204 case, with an attachment download
    as the navigation that never commits a document."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await _popup_sent_nowhere(tools, sites, "/dl")
                await _switch_to_the_popup(tools, sites)

    asyncio.run(run())


def test_the_run_tab_sent_to_a_204_still_reads_as_local(tmp_path: Path) -> None:
    """Found in review 523 r2 (also on main): a helper popup sent the run's own tab to
    the router's page through ``opener.location``, then to a public 204; browser_look
    was judged as public and read SECRET-ROUTER-ADMIN."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await _run_tab_sent_nowhere(tools, sites, "/204")
                out = await tools.call("browser_look", {})
                _not_read_as_public(tools, "browser_look", f"{sites.router}/secret", out)

    asyncio.run(run())


def test_the_run_tab_sent_to_a_download_still_reads_as_local(tmp_path: Path) -> None:
    """Found in review 523 r2: the run's own tab case, with an attachment download
    as the navigation that never commits a document."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await _run_tab_sent_nowhere(tools, sites, "/dl")
                out = await tools.call("browser_look", {})
                _not_read_as_public(tools, "browser_look", f"{sites.router}/secret", out)

    asyncio.run(run())


def test_wait_text_does_not_find_text_on_a_router_page_judged_public(tmp_path: Path) -> None:
    """Found in review 523 r2: after the 204 trick the wait's ``leaves`` read the same
    stale public address, so browser_wait_text reported the router page's text as shown
    while the gate had judged the page public."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await _run_tab_sent_nowhere(tools, sites, "/204")
                out = await tools.call("browser_wait_text", {"text": SECRET, "timeout_s": 1})
                judged_tool, target = tools.gate.checks[-1]
                assert judged_tool == "browser_wait_text"
                assert target.local_network or "the text showed" not in out, (
                    f"the wait found the router's text on a page judged public: {out[:200]!r}"
                )
                _not_read_as_public(tools, "browser_wait_text", f"{sites.router}/secret", out)

    asyncio.run(run())


def test_wait_text_follows_a_public_page_to_the_next(tmp_path: Path) -> None:
    """Found in review 523 r2 (the fix's own review): Playwright reports a move before
    Chrome says it made a new document, so a wait woken by the move read the public
    page's server as unknown and ended with a false "local network" refusal."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/first"})
                page = await tools.page()
                await page.evaluate(
                    f"setTimeout(() => {{ location.href = '{sites.public}/second'; }}, 300)"
                )
                result = await tools.call(
                    "browser_wait_text", {"text": "Second page", "timeout_s": 10}
                )
                assert "the text showed" in result, result[:300]

    asyncio.run(run())
