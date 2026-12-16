"""Playwright frame and merchant checks shared by approval and dispatch."""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Frame, Locator, Page

from maxd.browser.driver.act import resolve_ref
from maxd.browser.driver.fill_secret_logic import (
    amount_as_shown,
    origin_refusal,
    processor_frame_refusal,
)
from maxd.browser.driver.types import ElementRef


@dataclass(frozen=True, slots=True)
class CardApproval:
    merchant: str
    processor: str | None
    amount: str


async def _frame(locator: Locator, timeout_ms: int) -> Frame | None:
    try:
        handle = await locator.element_handle(timeout=timeout_ms)
        return await handle.owner_frame()
    except PlaywrightError:
        return None


async def _amount(page: Page, timeout_ms: int) -> str | None:
    try:
        text = await page.main_frame.locator("body").inner_text(timeout=timeout_ms)
    except PlaywrightError:
        return None
    # A clipped body could hide another total or cut through this one.
    return amount_as_shown(text) if len(text) <= 20000 else None


async def card_field_facts(
    page: Page, ref: str, issued_refs: Mapping[str, ElementRef], timeout_ms: int
) -> tuple[str | None, str | None]:
    """The processor host (empty if unreadable) and merchant total before approval."""
    frame = await _frame(await resolve_ref(page, ref, issued_refs, timeout_ms), timeout_ms)
    if frame is None:
        return "", None
    host = None
    if frame is not page.main_frame:
        try:
            parsed = urlsplit(frame.url)
            host = parsed.hostname
            if not host or parsed.port not in (None, 443):
                return "", None
        except ValueError:
            return "", None
    return host, await _amount(page, timeout_ms)


def _frame_refusal(
    page: Page, frame: Frame, host: str, processor: bool, approved_host: str | None
) -> str | None:
    if processor:
        ancestors: list[str] = []
        parent = frame
        while parent is not page.main_frame:
            parent = parent.parent_frame
            if parent is None or parent.is_detached():
                return "cross_origin_frame"
            ancestors.append(parent.url)
        return processor_frame_refusal(
            frame.url, frame is page.main_frame, ancestors, host, approved_host
        )
    if frame is not page.main_frame and origin_refusal(frame.url, host) is not None:
        return "cross_origin_frame"
    return None


async def element_frame_refusal(
    page: Page,
    locator: Locator,
    host: str,
    processor: bool,
    approved_host: str | None,
    timeout_ms: int,
) -> str | None:
    frame = await _frame(locator, timeout_ms)
    if frame is None:
        return "fill_failed"
    return _frame_refusal(page, frame, host, processor, approved_host)


async def payment_matches(
    page: Page,
    locator: Locator,
    top_href: str,
    frame_url: str,
    approved: CardApproval,
    timeout_ms: int,
) -> bool:
    """Read the same total last; then check the live frame tree without another await."""
    frame = await _frame(locator, timeout_ms)
    if frame is None or not approved.amount or await _amount(page, timeout_ms) != approved.amount:
        return False
    return (
        not frame.is_detached()
        and frame.url == frame_url
        and page.main_frame.url == top_href
        and origin_refusal(top_href, approved.merchant) is None
        and _frame_refusal(
            page, frame, approved.merchant, approved.processor is not None, approved.processor
        )
        is None
    )
