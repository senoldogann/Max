"""The owner's Safari, driven for real: open, read and act (task 634).

Mac only, and it needs the two settings the owner turns on once:
Automation for Max to send Apple events to Safari, and Safari's "Allow
JavaScript from Apple Events". Without either, the test says which and
skips; it never turns a setting on itself.

Run on the Mac: ``uv run pytest -m mac tests/integration/test_safari_mac.py``
"""

import shutil

import pytest

from maxd.safari.desk import SafariDesk, SafariError

pytestmark = pytest.mark.mac

PAGE = "https://example.com/"

#: Missing Mac prerequisites the test skips on: no osascript, macOS Automation
#: permission, or Safari's "Allow JavaScript from Apple Events" setting.
_PREREQUISITE_CODES = frozenset({"unavailable", "not_allowed", "javascript_off"})


def _desk() -> SafariDesk:
    if shutil.which("osascript") is None:
        pytest.skip("osascript is not on this machine")
    return SafariDesk()


@pytest.mark.mac_tcc
def test_safari_opens_reads_and_clicks_a_link() -> None:
    import asyncio

    desk = _desk()

    async def run() -> None:
        try:
            pin = await desk.open("test-run", PAGE, lambda url: None)
        except SafariError as error:
            if error.code not in _PREREQUISITE_CODES:
                raise
            pytest.skip(f"Safari is missing a Mac prerequisite: {error}")
        assert pin.opened
        page = await desk.read("test-run", 250, 6000, lambda url: None)
        assert page.url.startswith(PAGE.rstrip("/"))
        assert "Example Domain" in page.title
        link = next(
            (element for element in page.elements if element.role == "link"),
            None,
        )
        assert link is not None
        answer = await desk.step(
            "test-run", {"action": "click", "ref": link.ref, "name": link.name}, lambda url: None
        )
        assert answer.done, answer.detail

    asyncio.run(run())
