"""Integration tests: the review-523-r1 findings on real Chromium (task 615).

Bundled Chromium, headless. Two names on two servers: ``pub.example`` maps
to 127.0.0.1, which this module treats as a public address, and
``router.example`` maps to ``[::1]``, the owner's network. Only the address a
page was served from says which is local, as with a public name that
resolves to a router.
"""

import asyncio
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import cast

import pytest
from playwright.async_api import Page

from maxd.agent.tools.gate import ToolTarget
from maxd.browser.driver.run_tabs import MAX_RUN_TABS
from support.browser_two_hosts import (
    POLL_S,
    RUN,
    SECRET,
    browser_tools,
    treat_v4_loopback_as_public,
    two_sites,
    until_pages,
)
from support.waits import HANG_GUARD_SECONDS


@pytest.fixture(autouse=True)
def _loopback_v4_is_public(monkeypatch: pytest.MonkeyPatch) -> None:
    treat_v4_loopback_as_public(monkeypatch)


def test_a_tab_a_page_opened_to_a_local_host_is_never_read_as_public(tmp_path: Path) -> None:
    """review-523-r1 HIGH: a popup's first response arrives before Max listens, so its
    server was unknown and the tab passed as public: its title showed in the tab list
    and switching to it read the router's page without a System settings check."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/opener"})
                await until_pages(await tools.page(), 2)
                listed = await tools.call("browser_tabs", {})
                assert f"- tab 2: (title not read: local network) -> {sites.router}/secret" in (
                    listed
                )
                assert "Router" not in listed
                await tools.call("browser_tabs", {"action": "switch", "tab": 2})
                assert tools.gate.checks[-1] == (
                    "browser_tabs",
                    ToolTarget(f"{sites.router}/secret", "look", local_network=True),
                )

    asyncio.run(run())


def test_a_tab_a_click_opened_to_a_local_host_is_withheld(tmp_path: Path) -> None:
    """review-523-r1 HIGH, the same root cause on main: the run's own click adopts a
    target=_blank tab whose server was unknown, and its page was read as public."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/blank"})
                ref = re.search(r"(e\d+)  Open the admin", await tools.call("browser_links", {}))
                assert ref is not None
                acted = await tools.call(
                    "browser_act", {"steps": [{"action": "click", "ref": ref.group(1)}]}
                )
                assert SECRET not in acted and "Router" not in acted
                await tools.call("browser_look", {})
                assert tools.gate.checks[-1] == (
                    "browser_look",
                    ToolTarget(f"{sites.router}/secret", "look", local_network=True),
                )

    asyncio.run(run())


def test_a_page_cannot_open_more_tabs_than_the_run_limit(tmp_path: Path) -> None:
    """review-523-r1 MEDIUM: a page that opened 21 windows left the run with 22 tabs;
    the 8-tab limit held only for browser_tabs open."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                opened = await tools.call("browser_navigate", {"url": f"{sites.public}/flood"})
                page = await tools.page()
                session = await tools.browser.session()
                loop = asyncio.get_running_loop()
                deadline = loop.time() + HANG_GUARD_SECONDS
                closed = ""
                while "Max closed it" not in opened + closed:
                    assert loop.time() < deadline, "no popup was closed"
                    await asyncio.sleep(POLL_S)
                    closed += "\n".join(map(str, session.notices(RUN.run_id)))
                await _until_settled(page)
                listed = await tools.call("browser_tabs", {})
                assert f"# {MAX_RUN_TABS} tabs of this run" in listed
                assert sum(not item.is_closed() for item in page.context.pages) <= MAX_RUN_TABS

    asyncio.run(run())


async def _until_settled(page: Page) -> None:
    """Until every window the flood asked for has arrived and the extra ones are closed."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + HANG_GUARD_SECONDS
    while sum(not item.is_closed() for item in page.context.pages) > MAX_RUN_TABS:
        assert loop.time() < deadline, "the extra tabs were never closed"
        await asyncio.sleep(POLL_S)


def test_links_leave_out_links_no_scroll_reaches(tmp_path: Path) -> None:
    """review-523-r1 MEDIUM: a link far right of a page that cannot scroll sideways, and
    one fixed below the viewport, were listed as [off view] for the model to scroll to."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/hiding"})
                listed = await tools.call("browser_links", {})
                assert "Shown link" in listed
                assert "Below the fold" in listed and "[off view]" in listed
                assert "Far right" not in listed and "Fixed below" not in listed
                assert "# 2 hidden links left out" in listed

    asyncio.run(run())


def test_wait_text_ends_when_the_tab_reaches_a_withheld_page(tmp_path: Path) -> None:
    """review-523-r1 LOW: a wait that followed the tab onto a local page it never judged
    returned at once when the text was there and only at the timeout when it was not,
    so its length said what the withheld page shows. Now it ends on arrival, unfound."""

    async def run() -> None:
        with two_sites() as (sites, rules):
            async with browser_tools(tmp_path, rules) as tools:
                await tools.call("browser_navigate", {"url": f"{sites.public}/blank"})
                page = await tools.page()
                session = await tools.browser.session()
                found: list[bool] = []
                original = cast(Callable[..., Awaitable[bool]], session.wait_text)

                async def hop_while_waiting(*args: object) -> bool:
                    waiting = asyncio.ensure_future(original(*args))
                    await asyncio.sleep(0)
                    await page.evaluate(f"location.href = '{sites.router}/secret'")
                    found.append(await waiting)
                    return found[-1]

                session.wait_text = hop_while_waiting  # type: ignore[method-assign]
                result = await tools.call("browser_wait_text", {"text": SECRET, "timeout_s": 30})
                assert result.startswith("error [local_network]")
                assert SECRET not in result and "the text showed" not in result
                # The text is on the router's page; the wait still did not report it.
                assert found == [False]

    asyncio.run(run())
