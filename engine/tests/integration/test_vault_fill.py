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

from support.vault_fill_fixture import (
    SECRET,
    assert_canary_absent,
    field_length,
    ref_for,
    serve_https_pages,
    setup_vault_tools,
)


async def _fill_same_host(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, urls: tuple[str, str, str]
) -> None:
    tools, browser, runs, run_context, entry, _ = await setup_vault_tools(tmp_path)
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
            "host": "127.0.0.1",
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

    async def run(urls: tuple[str, str, str]) -> None:
        _, browser, _, run_context, _, _ = await setup_vault_tools(tmp_path)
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

    async def run(urls: tuple[str, str, str]) -> None:
        tools, browser, _, run_context, _, lookalike = await setup_vault_tools(tmp_path)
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

    async def run(urls: tuple[str, str, str]) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(tmp_path)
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

    async def run(urls: tuple[str, str, str]) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(tmp_path)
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
