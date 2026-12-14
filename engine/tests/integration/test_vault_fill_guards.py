"""Integration tests: the fill guards against real Chromium (task 310).

Owner control, a Stop, a policy Block and a page that moved on must
all refuse the fill with the field still empty — including when they
land while the snapshot that resolves the field is running, after
the gate already passed (third review, items 3-5).
"""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path

import pytest
from playwright.async_api import Locator, Page

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.approvals.types import GateRefusal
from maxd.browser.driver import fill_secret as fill_secret_module
from maxd.browser.driver.types import ElementRef
from support.fake_vault_helper import FakeVaultHelper
from support.gates import FullAutoGate
from support.policy_fixture import PolicyFixture
from support.vault_fill_fixture import (
    SECRET,
    FillUrls,
    field_length,
    ref_for,
    serve_https_pages,
    setup_vault_tools,
)

_PASSWORD_LENGTH = "() => document.getElementById('password').value.length"


class _HookHelper(FakeVaultHelper):
    """A helper that runs one armed hook while the secret is read."""

    def __init__(self) -> None:
        super().__init__(protocol_version=1)
        self._hook: Callable[[], Awaitable[None]] | None = None

    def arm(self, hook: Callable[[], Awaitable[None]]) -> None:
        self._hook = hook

    async def get(self, account: str) -> str:
        if self._hook is not None:
            hook, self._hook = self._hook, None
            await hook()
        return await super().get(account)


class _LiveDiesGate:
    """A gate whose live check dies on the call after the gate's own.

    The tool's refusal check and the fill's early check pass; the
    next call is the last check, immediately before the secret is
    sent — as a Stop landing while the field resolves would kill it.
    """

    def __init__(self) -> None:
        self._calls = 0

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        def live() -> GateRefusal | None:
            self._calls += 1
            if self._calls <= 2:
                return None
            return GateRefusal("ended", "This run has ended. The action was not taken.")

        return GateDecision(True, live=live)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def test_a_fill_is_refused_while_the_owner_has_control(tmp_path: Path) -> None:
    """The owner has control: the fill refuses and the field stays
    empty; handing control back lets the same fill through."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(urls[0])
            ref = ref_for(first, "textbox", "Password")
            browser.owner_control.take_over(run_context.run_id, "test")
            refused = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert refused.is_error
            assert refused.text.startswith("error [owner_has_control]:"), refused.text
            assert await field_length(browser, run_context.run_id, _PASSWORD_LENGTH) == 0
            browser.owner_control.hand_back(run_context.run_id, "test")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert not result.is_error, result.text
            assert await field_length(browser, run_context.run_id, _PASSWORD_LENGTH) == len(SECRET)
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_stop_after_the_gate_checks_refuses_at_the_last_check(tmp_path: Path) -> None:
    """The live check dies on the call after the gate's own checks:
    the last check, immediately before the secret is sent, refuses
    and the field stays empty (third review, item 3)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, _LiveDiesGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(urls[0])
            ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert result.is_error
            assert result.text.startswith("error [vault_run_ended]:"), result.text
            assert await field_length(browser, run_context.run_id, _PASSWORD_LENGTH) == 0
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_the_owner_taking_control_during_the_snapshot_refuses_the_fill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner takes control while the snapshot resolves the field:
    neither takeover nor Stop takes the session lock, so only the
    last check before the send can refuse this (item 3)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        original = fill_secret_module.resolve_ref

        async def take_over_then_resolve(
            page: Page, ref: str, issued_refs: Mapping[str, ElementRef], timeout_ms: int
        ) -> Locator:
            browser.owner_control.take_over(run_context.run_id, "test")
            return await original(page, ref, issued_refs, timeout_ms)

        monkeypatch.setattr(fill_secret_module, "resolve_ref", take_over_then_resolve)
        try:
            first = await view.navigate(urls[0])
            ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert result.is_error
            assert result.text.startswith("error [owner_has_control]:"), result.text
            assert await field_length(browser, run_context.run_id, _PASSWORD_LENGTH) == 0
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_block_during_the_helper_read_refuses_the_fill(tmp_path: Path) -> None:
    """The real ApprovalGate with a PolicyStore: web_browsing is set
    to Block while the fake helper is being read, and the fill
    refuses as vault_blocked (task 386 typed live refusal) (third review, item 4). The old test
    used a dying live check, so it would have passed even if live()
    ignored the policy."""

    async def run(urls: FillUrls) -> None:
        (tmp_path / "policy").mkdir()
        fixture = PolicyFixture(tmp_path / "policy", 3)
        run_context = fixture.run("full_auto")
        helper = _HookHelper()
        tools, browser, _, _, entry, _ = await setup_vault_tools(
            tmp_path,
            urls.resolver_rules,
            fixture.gate,
            helper=helper,
            run_context=run_context,
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(urls[0])
            ref = ref_for(first, "textbox", "Password")

            async def block() -> None:
                fixture.set_policy("web_browsing", "block")

            helper.arm(block)
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert fixture.policy.read().choice_for("web_browsing") == "block"
            assert result.is_error
            assert result.text.startswith("error [vault_blocked]:"), result.text
            assert await field_length(browser, run_context.run_id, _PASSWORD_LENGTH) == 0
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_url_change_during_the_helper_read_refuses_as_changed(tmp_path: Path) -> None:
    """The page moves on after the gate judged its URL: the fill
    requires the top-level URL to still equal the judged one and
    refuses as changed, as browser_act does (item 5)."""

    async def run(urls: FillUrls) -> None:
        helper = _HookHelper()
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate(), helper=helper
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(urls[0])
            ref = ref_for(first, "textbox", "Password")
            session = await browser.session()

            async def move_on() -> None:
                await session.on_page(
                    run_context.run_id,
                    lambda page: page.evaluate("() => history.pushState({}, '', '/moved')"),
                )

            helper.arm(move_on)
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert result.is_error
            assert result.text == "The page changed while waiting for approval; look again."
            assert await field_length(browser, run_context.run_id, _PASSWORD_LENGTH) == 0
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))
