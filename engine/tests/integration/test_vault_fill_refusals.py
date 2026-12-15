"""Integration tests: fill_secret refusals against real Chromium (task 310).

A lookalike host, a hidden field, a cross-origin iframe and a plain
HTTP page are all refused, and the secret never reaches the field.
"""

import asyncio
from pathlib import Path
from urllib.parse import urlsplit

from maxd.browser.driver import parse_snapshot_refs
from maxd.browser.driver.read import ApprovedRead
from support.gates import FullAutoGate
from support.vault_fill_fixture import (
    BANK_HOST,
    SECRET,
    FillUrls,
    field_length,
    ref_for,
    serve_https_pages,
    setup_vault_tools,
)


def test_a_lookalike_host_is_refused(tmp_path: Path) -> None:
    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, _, lookalike = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id, str)
        try:
            first = await view.navigate(urls[0])
            password_ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(
                run_context, {"ref": lookalike.id, "field": password_ref}
            )
            assert result.is_error
            assert result.text.startswith("error [vault_host_mismatch]:")
            assert SECRET not in result.text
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


def test_hidden_fields_are_refused(tmp_path: Path) -> None:
    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id, str)
        try:
            first = await view.navigate(urls[0])
            hidden_ref = ref_for(first, "textbox", "Hidden")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": hidden_ref})
            assert result.is_error
            assert result.text.startswith("error [vault_not_visible]:"), result.text
            assert SECRET not in result.text
            # The off-screen field is outside the viewport, so the model
            # finds it by search; it is refused the same way.
            found = await view.find("Off-screen", ApprovedRead(await view.current_url(), True))
            offscreen_ref = ref_for(found, "textbox", "Off-screen")
            offscreen = await tools.fill_secret(
                run_context, {"ref": entry.id, "field": offscreen_ref}
            )
            assert offscreen.is_error
            assert offscreen.text.startswith("error [vault_not_visible]:"), offscreen.text
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('hidden-password').value.length",
                )
                == 0
            )
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('offscreen-password').value.length",
                )
                == 0
            )
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_cross_origin_iframe_is_refused(tmp_path: Path) -> None:
    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id, str)
        try:
            first = await view.navigate(urls[0])
            # The cross-origin frame's password field is the second
            # "Frame password" in the snapshot: the same-origin one
            # comes first, so take the last match.
            refs = [
                ref
                for ref, element in parse_snapshot_refs(first).items()
                if element.role == "textbox" and element.name == "Frame password"
            ]
            assert len(refs) == 2, first
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": refs[1]})
            assert result.is_error
            assert result.text.startswith("error [vault_cross_origin_frame]:"), result.text
            assert SECRET not in result.text
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_non_default_https_port_is_refused(tmp_path: Path) -> None:
    """The spec compares origins, and a port is part of one: a page on
    a non-default https port is another origin than the entry's host."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id, str)
        try:
            port = urlsplit(urls[1]).port
            assert port is not None and port != 443
            first = await view.navigate(f"https://{BANK_HOST}:{port}/")
            password_ref = ref_for(first, "textbox", "Frame password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": password_ref})
            assert result.is_error
            assert result.text.startswith("error [vault_bad_port]:"), result.text
            assert SECRET not in result.text
            assert await field_length(
                browser,
                run_context.run_id,
                "() => document.getElementById('frame-password').value.length",
            ) == len("frame-secret-1")
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_a_text_field_with_a_password_autocomplete_is_refused(tmp_path: Path) -> None:
    """wrong_field needs input type=password: a current-password
    autocomplete on a text input or a textarea is refused."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id, str)
        try:
            first = await view.navigate(urls[0])
            text_ref = ref_for(first, "textbox", "Text password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": text_ref})
            assert result.is_error
            assert result.text.startswith("error [vault_wrong_field]:"), result.text
            area_ref = ref_for(first, "textbox", "Area password")
            area = await tools.fill_secret(run_context, {"ref": entry.id, "field": area_ref})
            assert area.is_error
            assert area.text.startswith("error [vault_wrong_field]:"), area.text
            assert SECRET not in result.text + area.text
            assert (
                await field_length(
                    browser,
                    run_context.run_id,
                    "() => document.getElementById('text-password').value.length",
                )
                == 0
            )
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_an_http_page_is_refused(tmp_path: Path) -> None:
    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id, str)
        try:
            first = await view.navigate(urls[2])
            password_ref = ref_for(first, "textbox", "Password")
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": password_ref})
            assert result.is_error
            assert result.text.startswith("error [vault_not_https]:"), result.text
            assert SECRET not in result.text
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))


def test_two_frames_at_one_url_fail_closed(tmp_path: Path) -> None:
    """Two same-origin frames share one URL: no URL match can tell
    them apart, so the frame stays ambiguous and the fill fails
    closed instead of filling the wrong frame (second review,
    finding 2)."""

    async def run(urls: FillUrls) -> None:
        tools, browser, _, run_context, entry, _ = await setup_vault_tools(
            tmp_path, urls.resolver_rules, FullAutoGate()
        )
        view = browser.view(run_context.run_id, str)
        try:
            first = await view.navigate(f"{urls[0]}two-frames")
            refs = [
                ref
                for ref, element in parse_snapshot_refs(first).items()
                if element.role == "textbox" and element.name == "Frame password"
            ]
            assert len(refs) == 2, first
            result = await tools.fill_secret(run_context, {"ref": entry.id, "field": refs[0]})
            assert result.is_error
            assert result.text.startswith("error [vault_fill_failed]:"), result.text
            assert SECRET not in result.text
        finally:
            await browser.close()

    with serve_https_pages(tmp_path) as urls:
        asyncio.run(run(urls))
