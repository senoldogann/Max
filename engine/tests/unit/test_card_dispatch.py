"""Card approval must still describe the page at dispatch (task 886)."""

import asyncio
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

from maxd.browser.driver import fill_secret as driver

_URL = "https://merchant.example/order"
_TOTAL = "Total €49.00"


_AMOUNTS = ("price", "currency", "ambiguous", "unreadable", "absent", "clipped", "unapproved")
_DESTINATIONS = ("merchant", "processor", "detached", "navigated", "orphan")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        *((case, "payment_changed") for case in _AMOUNTS + _DESTINATIONS),
        ("stop", "run_ended"),
        ("same", None),
        ("same-merchant", None),
    ],
)
def test_dispatch_requires_current_payment(
    monkeypatch: pytest.MonkeyPatch, change: str, code: str | None
) -> None:
    """Review of PR #1018: a change during setup escaped the earlier frame check."""
    page, seen, dispatch = _checkout(monkeypatch, change)
    frame_host = None if change == "same-merchant" else "js.stripe.com"

    def live() -> str | None:
        seen.append("live")
        return "run_ended" if change == "stop" and "read" in seen else None

    result = asyncio.run(
        driver.fill_secret_field(
            page,
            "e1",
            {},
            500,
            "merchant.example",
            "",
            _URL,
            live,
            frozenset({"cc-name"}),
            frame_host is not None,
            frame_host,
            approved_amount=None if change == "unapproved" else "€49.00",
        )
    )
    assert dispatch.await_count == int(code is None)
    assert (result.ok, result.code) == (code is None, code)
    if code is None:
        assert seen == ["world", "read", "live", "dispatch"]


def _checkout(monkeypatch: pytest.MonkeyPatch, change: str) -> tuple[Page, list[str], AsyncMock]:
    seen: list[str] = []
    top = SimpleNamespace(url=_URL, parent_frame=None, is_detached=lambda: False)
    field = SimpleNamespace(
        url="https://js.stripe.com/form",
        parent_frame=top,
        is_detached=lambda: change == "detached" and "read" in seen,
    )
    frame = top if change == "same-merchant" else field

    async def read(*, timeout: int) -> str:
        assert timeout == 500
        seen.append("read")
        if change == "navigated":
            top.url = _URL + "/next"
        if change == "orphan":
            field.parent_frame = None
        if change == "unreadable":
            raise PlaywrightError("unavailable")
        return {
            "price": "Total €99.00",
            "currency": "Total $49.00",
            "ambiguous": _TOTAL + "\nTotal €99.00",
            "absent": "",
            "clipped": _TOTAL + "\n" * 20000 + "Total €99.00",
        }.get(change, _TOTAL)

    def world(*args: object) -> int:
        seen.append("world")
        if change == "merchant":
            top.url = "https://other.example/order"
        if change == "processor":
            field.url = "https://checkout.adyen.com/form"
        return 1

    def send(*args: object) -> dict[str, int | bool]:
        seen.append("dispatch")
        return {"ok": True, "length": 0}

    dispatch = AsyncMock(side_effect=send)
    top.locator = Mock(return_value=SimpleNamespace(inner_text=read))
    context = Mock(new_cdp_session=AsyncMock(return_value=Mock(detach=AsyncMock())))
    handle = Mock(owner_frame=AsyncMock(return_value=frame))
    locator = Mock(element_handle=AsyncMock(return_value=handle))
    monkeypatch.setattr(driver, "resolve_ref", AsyncMock(return_value=locator))
    monkeypatch.setattr(driver, "_mark_element", AsyncMock(return_value={}))
    monkeypatch.setattr(driver, "_unmark", AsyncMock())
    monkeypatch.setattr(driver, "_element_frame_url", AsyncMock(return_value=frame.url))
    monkeypatch.setattr(driver, "create_isolated_world", AsyncMock(side_effect=world))
    monkeypatch.setattr(driver, "call_in_isolated_world", dispatch)
    return cast(Page, SimpleNamespace(main_frame=top, context=context)), seen, dispatch
