"""Integration tests: the card fill's processor-frame checks on real Chromium (task 311).

Found in the review of #1018: the fill let any payment-processor frame take
the card (not only the one the owner was shown), and checked only the field's
own frame, not the frames above it. A foreign frame that embeds a processor
frame, a foreign card frame and a different processor frame are all refused
with the processor flag on; the processor frame the owner approved, directly
under the merchant page, is filled.
"""

import asyncio
from pathlib import Path

from playwright.async_api import Locator, Page

from maxd.browser.driver import fill_secret as fill_secret_module
from maxd.browser.driver import parse_snapshot_refs
from maxd.browser.service import BrowserService
from support.card_frame_pages import (
    PROCESSOR_HOST,
    CardFrameUrls,
    serve_card_frame_pages,
)
from support.gates import FullAutoGate
from support.vault_fill_fixture import BANK_HOST, SECRET, ref_for, setup_vault_tools

_CARD_TOKENS = frozenset({"cc-number"})
_TIMEOUT_MS = 5000


async def _fill(
    browser: BrowserService, run_id: str, path: str, approved_frame_host: str | None
) -> tuple[bool, str | None]:
    """Open ``path`` on the merchant and fill its card field as the tool does."""
    view = browser.view(run_id, str)
    snapshot = await view.navigate(f"https://{BANK_HOST}{path}")
    ref = ref_for(snapshot, "textbox", "Card number")
    result = await browser.fill_secret(
        run_id,
        ref,
        parse_snapshot_refs(snapshot)[ref],
        BANK_HOST,
        SECRET,
        await view.current_url(),
        lambda: True,
        field_tokens=_CARD_TOKENS,
        allow_processor_frame=True,
        approved_frame_host=approved_frame_host,
        approved_amount="€12.00",
    )
    assert SECRET not in repr(result)
    return result.ok, result.code


async def _script_fill(
    browser: BrowserService, run_id: str, path: str, depth: int, top_href: str
) -> tuple[bool, str | None, str]:
    """Run the isolated fill script alone (Python's frame checks skipped) on the
    card field ``depth`` frames down, claiming ``top_href`` as the top page."""
    view = browser.view(run_id, str)
    await view.navigate(f"https://{BANK_HOST}{path}")
    session = await browser.session()

    async def run(page: Page) -> tuple[bool, str | None, str]:
        scope = page.frame_locator("iframe")
        for _ in range(depth - 1):
            scope = scope.frame_locator("iframe")
        locator: Locator = scope.locator("input")
        result = await fill_secret_module._fill_isolated(  # pyright: ignore[reportPrivateUsage]
            page, locator, SECRET, top_href, _TIMEOUT_MS, lambda: None, _CARD_TOKENS, True
        )
        return result.ok, result.code, await locator.input_value()

    outcome = await session.on_page(run_id, run)
    assert isinstance(outcome, tuple)
    return outcome


def _run(tmp_path: Path, scenario: str) -> None:
    async def run(urls: CardFrameUrls) -> None:
        _, browser, _, run_context, _, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        try:
            await SCENARIOS[scenario](browser, run_context.run_id)
        finally:
            await browser.close()

    with serve_card_frame_pages(tmp_path) as urls:
        asyncio.run(run(urls))


async def _processor_directly_under_the_top_page(browser: BrowserService, run_id: str) -> None:
    ok, code = await _fill(browser, run_id, "/direct", PROCESSOR_HOST)
    assert (ok, code) == (True, None)


async def _a_different_approved_frame_host_refuses(browser: BrowserService, run_id: str) -> None:
    for approved in (None, "checkoutshopper-live.adyen.com"):
        assert await _fill(browser, run_id, "/direct", approved) == (False, "cross_origin_frame")


async def _processor_nested_in_a_foreign_frame_refuses(
    browser: BrowserService, run_id: str
) -> None:
    assert await _fill(browser, run_id, "/nested", PROCESSOR_HOST) == (False, "cross_origin_frame")


async def _a_foreign_frame_refuses_with_the_flag_on(browser: BrowserService, run_id: str) -> None:
    assert await _fill(browser, run_id, "/foreign", PROCESSOR_HOST) == (
        False,
        "cross_origin_frame",
    )


async def _the_script_checks_the_frame_origin_itself(browser: BrowserService, run_id: str) -> None:
    top = f"https://{BANK_HOST}/foreign"
    assert await _script_fill(browser, run_id, "/foreign", 1, top) == (
        False,
        "cross_origin_frame",
        "",
    )


async def _the_script_checks_the_frames_above_it(browser: BrowserService, run_id: str) -> None:
    top = f"https://{BANK_HOST}/nested"
    assert await _script_fill(browser, run_id, "/nested", 2, top) == (
        False,
        "cross_origin_frame",
        "",
    )


async def _the_script_refuses_a_top_page_that_moved(browser: BrowserService, run_id: str) -> None:
    moved = "https://shop.example/direct"
    assert await _script_fill(browser, run_id, "/direct", 1, moved) == (
        False,
        "host_mismatch",
        "",
    )
    top = f"https://{BANK_HOST}/direct"
    ok, code, value = await _script_fill(browser, run_id, "/direct", 1, top)
    assert (ok, code, value) == (True, None, SECRET)


SCENARIOS = {
    "direct": _processor_directly_under_the_top_page,
    "other_host": _a_different_approved_frame_host_refuses,
    "nested": _processor_nested_in_a_foreign_frame_refuses,
    "foreign": _a_foreign_frame_refuses_with_the_flag_on,
    "script_origin": _the_script_checks_the_frame_origin_itself,
    "script_ancestors": _the_script_checks_the_frames_above_it,
    "script_top": _the_script_refuses_a_top_page_that_moved,
}


def test_the_approved_processor_frame_under_the_top_page_is_filled(tmp_path: Path) -> None:
    _run(tmp_path, "direct")


def test_a_processor_frame_other_than_the_approved_one_is_refused(tmp_path: Path) -> None:
    _run(tmp_path, "other_host")


def test_a_processor_frame_inside_a_foreign_frame_is_refused(tmp_path: Path) -> None:
    _run(tmp_path, "nested")


def test_a_foreign_frame_is_refused_while_the_processor_flag_is_on(tmp_path: Path) -> None:
    _run(tmp_path, "foreign")


def test_the_fill_script_checks_the_frame_origin_not_the_flag(tmp_path: Path) -> None:
    _run(tmp_path, "script_origin")


def test_the_fill_script_checks_every_frame_above_the_field(tmp_path: Path) -> None:
    _run(tmp_path, "script_ancestors")


def test_the_fill_script_refuses_when_the_top_page_is_not_the_checked_one(tmp_path: Path) -> None:
    _run(tmp_path, "script_top")
