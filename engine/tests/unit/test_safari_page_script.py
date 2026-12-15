"""Safari's page script, run for real in Chromium: the run's marker, hidden values,
and the secret-field refusal at step time (task 634 review).

Safari is not on the test machine; the script is plain DOM code, so a
headless Chromium page served from a route (no port is bound) runs it.
"""

import asyncio
import json
from collections.abc import Awaitable, Callable

from playwright.async_api import Page, Route, async_playwright

from maxd.agent.tools.safari import render_view
from maxd.json_types import JsonObject
from maxd.safari.osascript import SAFARI_SCRIPT
from maxd.safari.page_script import page_command
from maxd.safari.types import PageRead, ReadReply, StepReply
from support.waits import HANG_GUARD_SECONDS

TOKEN = "0123456789abcdef0123456789abcdef"

FORM = """<!doctype html><title>Bank</title>
<input id="email" aria-label="Email" value="ada@example.com">
<input id="password" aria-label="Password" type="password" value="Owner$Secret9">
<input id="current" aria-label="Current" autocomplete="current-password" value="Typed$Secret8">
<input id="code" aria-label="Code" autocomplete="one-time-code" value="481516">
<input id="masked" aria-label="PIN" style="-webkit-text-security: disc" value="Masked$7">
<input id="card" aria-label="Card number" autocomplete="cc-number" value="4111111111111111">
<input id="csc" aria-label="Security code" autocomplete="section-pay cc-csc" value="737">
<select id="month" aria-label="Expiry month" autocomplete="cc-exp-month">
  <option value="">--</option><option value="07" selected>July</option></select>
<input id="later" aria-label="Nickname" value="">
"""

# The month list is page text (innerText lists every option); which one is
# chosen is not, and is checked on the element.
SECRETS = ("Owner$Secret9", "Typed$Secret8", "481516", "Masked$7", "4111111111111111", "737")


async def _serve(route: Route) -> None:
    await route.fulfill(status=200, content_type="text/html", body=FORM)


def _in_chromium(scenario: Callable[[Page], Awaitable[None]]) -> None:
    async def run() -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS), async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                context = await browser.new_context()
                await context.route("https://bank.example/**", _serve)
                page = await context.new_page()
                await page.goto("https://bank.example/login")
                await scenario(page)
            finally:
                await browser.close()

    asyncio.run(run())


async def _command(page: Page, command: JsonObject, adopt: bool = False) -> JsonObject:
    marked: JsonObject = {**command, "tab": TOKEN, "adopt": adopt}
    said = await page.evaluate(page_command(marked))
    return json.loads(said)


async def _read(page: Page, adopt: bool = False) -> PageRead:
    reply = ReadReply.model_validate(
        await _command(page, {"op": "read", "limit": 50, "text_chars": 500}, adopt)
    )
    assert reply.page is not None, reply
    return reply.page


def test_a_read_never_returns_a_secret_or_card_value() -> None:
    """Review of task 634 (finding 1, probe test_safari_read_shows_password_value):
    describe() returned element.value for every input, type=password included,
    so a password Safari AutoFilled or the owner typed went to the model."""

    async def scenario(page: Page) -> None:
        said = json.dumps(
            await _command(page, {"op": "read", "limit": 50, "text_chars": 500}, True)
        )
        for secret in SECRETS:
            assert secret not in said, secret
        read = await _read(page)
        named = {element.name: element for element in read.elements}
        assert named["Email"].value == "ada@example.com"
        for name in ("Password", "Current", "Code", "PIN", "Card number", "Security code"):
            assert named[name].value is None and named[name].filled, name
        month = named["Expiry month"]
        assert month.filled and month.value is None and month.options == ()
        assert named["PIN"].mark == "password"
        view = render_view(read)
        assert 'textbox "Password" (filled)' in view
        assert "ada@example.com" in view

    _in_chromium(scenario)


def test_a_field_that_became_secret_after_the_read_is_not_filled() -> None:
    """Review of task 634 (finding 5): the secret-field rule was judged on the
    read's mark only, so a field the page turned into a password field (or
    masked with -webkit-text-security) after the read was still filled."""

    async def scenario(page: Page) -> None:
        read = await _read(page, adopt=True)
        nickname = next(element for element in read.elements if element.name == "Nickname")
        email = next(element for element in read.elements if element.name == "Email")
        await page.evaluate("document.getElementById('later').type = 'password'")
        await page.evaluate("document.getElementById('email').style.webkitTextSecurity = 'disc'")
        for element in (nickname, email):
            step: JsonObject = {
                "action": "fill",
                "ref": element.ref,
                "name": element.name,
                "text": "x",
            }
            reply = StepReply.model_validate(await _command(page, {"op": "step", "step": step}))
            assert reply.step is not None and not reply.step.done, reply
            assert "never types" in reply.step.detail
        assert await page.evaluate("document.getElementById('later').value") == ""
        assert await page.evaluate("document.getElementById('email').value") == "ada@example.com"

    _in_chromium(scenario)


def test_a_tab_without_the_run_marker_gets_nothing_done() -> None:
    """Review of task 634 (finding 3): the script ran in whatever tab the pinned
    index named. It now runs only in a tab holding the run's marker."""

    async def scenario(page: Page) -> None:
        foreign = await _command(page, {"op": "read", "limit": 50, "text_chars": 500})
        assert foreign == {"ok": False, "foreign": True}
        assert await page.evaluate("window.__maxSafariRefs === undefined")
        await _read(page, adopt=True)
        # A same-site page in the same tab keeps the marker in sessionStorage.
        await page.goto("https://bank.example/next")
        await _read(page)
        other = await page.context.new_page()
        await other.goto("https://bank.example/login")
        assert await _command(other, {"op": "where", "text_chars": 0}) == {
            "ok": False,
            "foreign": True,
        }

    _in_chromium(scenario)


def test_the_safari_script_parses() -> None:
    """The Apple-event script is JavaScript too; a syntax slip would only show on a Mac."""

    async def scenario(page: Page) -> None:
        assert await page.evaluate("(text) => typeof new Function(text)", SAFARI_SCRIPT) == (
            "function"
        )

    _in_chromium(scenario)
