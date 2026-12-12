"""Integration test: fill_secret against real Chromium on a local page (task 310).

The vault side uses ``FakeVaultHelper``; the browser side is a local
test page served over HTTPS with a self-signed certificate. The canary
secret must appear in no tool result, log line, trail row or later
page read.
"""

import asyncio
import json
import logging
from pathlib import Path

import pytest
from playwright.async_api import Page

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from support.gates import FullAutoGate
from support.vault_fill_fixture import (
    BANK_HOST,
    SECRET,
    FillUrls,
    assert_canary_absent,
    field_length,
    ref_for,
    serve_https_pages,
    setup_vault_tools,
)


async def _fill_same_host(tmp_path: Path, caplog: pytest.LogCaptureFixture, urls: FillUrls) -> None:
    tools, browser, runs, run_context, entry, _ = await setup_vault_tools(
        tmp_path, urls.resolver_rules, FullAutoGate()
    )
    view = browser.view(run_context.run_id)
    try:
        caplog.set_level(logging.DEBUG)
        first = await view.navigate(urls[0])
        password_ref = ref_for(first, "textbox", "Password")
        frame_ref = ref_for(first, "textbox", "Frame password")
        result = await tools.fill_secret(run_context, {"ref": entry.id, "field": password_ref})
        assert not result.is_error
        assert json.loads(result.text) == {
            "filled": True,
            "kind": "password",
            "host": BANK_HOST,
        }
        # The same-origin iframe's field fills from its own frame too.
        frame_result = await tools.fill_secret(run_context, {"ref": entry.id, "field": frame_ref})
        assert not frame_result.is_error
        # The value stuck (length only), and the input event fired,
        # so a page listening for it sees the fill.
        assert await field_length(
            browser,
            run_context.run_id,
            "() => document.getElementById('password').value.length",
        ) == len(SECRET)
        assert await field_length(
            browser,
            run_context.run_id,
            "() => document.querySelectorAll('iframe')[0].contentDocument"
            ".getElementById('frame-password').value.length",
        ) == len(SECRET)
        session = await browser.session()
        assert await session.on_page(
            run_context.run_id, lambda page: page.evaluate("() => window.pwInputFired")
        )
        assert await session.on_page(
            run_context.run_id,
            lambda page: page.evaluate(
                "() => document.querySelectorAll('iframe')[0].contentWindow.frameInputFired"
            ),
        )
        # The canary appears in no tool result, log, trail row or later read.
        after = await view.look()
        assert_canary_absent(result.text, frame_result.text, after, caplog.text)
        events = runs.list_events(run_context.run_id, 0)
        fills = [event for event in events if event.type == "vault_fill"]
        assert len(fills) == 2
        assert all(event.data["length"] == len(SECRET) for event in fills)
        assert_canary_absent(*(json.dumps(event.data) for event in events))
        # The filled field reads as hidden, not as its value.
        assert "[hidden]" in after
    finally:
        await browser.close()


def test_same_host_fill_works_and_the_secret_never_leaks(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with serve_https_pages(tmp_path) as urls:
        asyncio.run(_fill_same_host(tmp_path, caplog, urls))


def test_a_prefilled_frame_password_stays_hidden(tmp_path: Path) -> None:
    """The frame password already holds a value, and the snapshot
    hides it — including in the cross-origin frame, whose DOM the
    engine cannot read: unreadable fields fail closed (finding 4),
    and the field facts come from one evaluate per snapshot (finding 15)."""

    async def run(urls: FillUrls) -> None:
        _, browser, _, run_context, _, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(urls[0])
            assert "frame-secret-1" not in first
            assert "[hidden]" in first
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_spoofed_url_object_cannot_steal_the_secret(tmp_path: Path) -> None:
    """The page replaces window.URL so a page-world hostname read
    says localhost: the localhost entry is refused from the
    Python-side URL, and the page's listener captures nothing
    (finding 1)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, _, lookalike = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(f"{urls[0]}spoof")
            ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": lookalike.id, "field": ref})
            assert result.is_error
            assert result.text.startswith("error [vault_host_mismatch]:"), result.text
            assert SECRET not in result.text
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('password').value.length",
                )
                == 0
            )
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => window.captured === null ? 0 : window.captured.length",
                )
                == 0
            )
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_mismatched_fill_is_redacted_from_the_view(tmp_path: Path) -> None:
    """The echo page clears the field after the page reads it, so the
    fill fails the check — and the secret is redacted from the view
    even though the fill was refused (finding 2)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(f"{urls[0]}echo")
            echo_ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": echo_ref})
            assert result.is_error
            assert result.text.startswith("error [vault_fill_mismatch]:"), result.text
            raw = await view.look()
            assert SECRET in raw  # the echo proves the secret was in the snapshot
            redacted = run_context.activity.redact(raw)
            assert SECRET not in redacted
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_fill_is_refused_while_the_owner_has_control(tmp_path: Path) -> None:
    """The owner takes control mid-fill: the tool re-checks owner
    control right before the fill, and the field stays empty
    (finding 9)."""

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
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('password').value.length",
                )
                == 0
            )
            browser.owner_control.hand_back(run_context.run_id, "test")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert not result.is_error, result.text
            assert await field_length(
                browser,
                run_context.run_id,
                "() => document.getElementById('password').value.length",
            ) == len(SECRET)
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


class _LiveDiesGate:
    """A gate whose live check dies after the first call.

    The gate passes the fill, and the live check passes once more
    for the tool's own refusal check — then the check dies, as a
    Stop or a policy change to Block arriving while the secret is
    read from the helper would kill it. The helper read is the only
    await between the gate check and the fill, so the second live
    call is the re-check inside the fill.
    """

    def __init__(self) -> None:
        self._calls = 0

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        def live() -> bool:
            self._calls += 1
            return self._calls == 1

        return GateDecision(True, live=live)

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def test_a_fill_on_a_fragment_url_uses_the_isolated_world(tmp_path: Path) -> None:
    """A /login#signin page fills in the isolated world: CDP leaves
    the fragment out of the frame URL, so matching on the URL alone
    sent every fragment page to the main world — and after fix 1 to
    a refusal (second review, finding 2)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(f"{urls[0]}#signin")
            ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert not result.is_error, result.text
            assert await field_length(
                browser,
                run_context.run_id,
                "() => document.getElementById('password').value.length",
            ) == len(SECRET)
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_cross_origin_iframe_cannot_steal_the_secret(tmp_path: Path) -> None:
    """The cross-origin frame sets an Object.prototype setter for
    the secret and makes setAttribute throw, forcing the old
    main-world fallback — which handed it the password before the
    fill script ran. The fill now fails closed before the secret
    leaves Python, and STOLEN stays null (second review, finding 1)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(f"{urls[0]}steal")
            ref = ref_for(first, "textbox", "Frame password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert result.is_error
            assert result.text.startswith("error [vault_cross_origin_frame]:"), result.text
            assert SECRET not in result.text

            async def steal_probe(page: Page) -> tuple[object, int]:
                for frame in page.frames:
                    if "steal-frame" in frame.url:
                        stolen = await frame.evaluate("() => window.STOLEN ?? null")
                        length = await frame.evaluate(
                            "() => document.getElementById('frame-password').value.length"
                        )
                        assert isinstance(length, int)
                        return stolen, length
                raise AssertionError("no steal frame")

            session = await browser.session()
            stolen, length = await session.on_page(run_context.run_id, steal_probe)
            assert stolen is None
            assert length == 0
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_copied_marker_does_not_steer_the_fill_to_a_decoy(tmp_path: Path) -> None:
    """The page copies the fill marker onto a decoy field that comes
    first: the isolated world fills only when exactly one element
    carries the marker, so the fill is refused and both fields stay
    empty (second review, finding 2)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(f"{urls[0]}decoy")
            ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert result.is_error
            assert result.text.startswith("error [vault_fill_failed]:"), result.text
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('password').value.length",
                )
                == 0
            )
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('decoy-password').value.length",
                )
                == 0
            )
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_top_url_change_during_the_fill_is_refused(tmp_path: Path) -> None:
    """The page changes the top URL while the fill is set up: the
    isolated world compares the top href with the href Python
    checked, so the fill is refused instead of filling under a
    changed top (second review, finding 2)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id)
        try:
            first = await view.navigate(f"{urls[0]}pushstate")
            ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": ref})
            assert result.is_error
            assert result.text.startswith("error [vault_host_mismatch]:"), result.text
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('password').value.length",
                )
                == 0
            )
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_stop_during_the_helper_read_refuses_the_fill(tmp_path: Path) -> None:
    """The owner stops the run while the secret is read from the
    helper: the gate passed, but the fill re-checks the gate's live
    check under the session lock, next to the owner-control check,
    and refuses (second review, finding 5)."""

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
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('password').value.length",
                )
                == 0
            )
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_block_during_the_helper_read_refuses_the_fill(tmp_path: Path) -> None:
    """The policy changes to Block while the secret is read from the
    helper: the gate passed, but the fill re-checks the gate's live
    check under the session lock, next to the owner-control check,
    and refuses (second review, finding 5)."""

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
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('password').value.length",
                )
                == 0
            )
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))
