"""browser_create_login against the real vault store and its unique login index (task 634).

The unit tests in ``test_create_login`` use a store without SQLite; these run the
same tool on a real ``VaultStore`` over a migrated database, so the index
``vault_entries_password_login`` and the swap's transaction are what is tested.
"""

import asyncio
import json
from pathlib import Path
from typing import cast

from test_create_login import FakeBrowser, FakeGate, FakeRuns
from test_create_login import _run as run_context  # pyright: ignore[reportPrivateUsage]

from maxd.agent.tools.browser_login import LOGIN_REFUSALS, BrowserLoginTools
from maxd.store.db import initialize_database
from maxd.vault.store import VaultEntry, VaultStore
from support.fake_vault_helper import FakeVaultHelper

OLD_BLOB = '{"password":"old-pass-1"}'


def _vault(tmp_path: Path) -> tuple[VaultStore, FakeVaultHelper]:
    database = tmp_path / "vault.db"
    initialize_database(database)
    helper = FakeVaultHelper(protocol_version=1)
    return VaultStore(database, helper), helper


def _seed(store: VaultStore, username: str) -> VaultEntry:
    return asyncio.run(
        store.create(
            kind="password",
            label="shop.example",
            blob=OLD_BLOB,
            host="shop.example",
            username_hint=username,
            card_brand=None,
            card_last4=None,
            source="chrome",
            now="2026-12-01T00:00:00Z",
        )
    )


def _tools(store: VaultStore, browser: FakeBrowser) -> BrowserLoginTools:
    return BrowserLoginTools(
        cast(object, browser),  # type: ignore[arg-type]
        cast(object, FakeGate()),  # type: ignore[arg-type]
        store,
        cast(object, FakeRuns()),  # type: ignore[arg-type]
    )


def _create(tools: BrowserLoginTools, username: str, **more: object) -> tuple[bool, str]:
    arguments: dict[str, object] = {"username": username, "password_field": "p1", **more}
    result = asyncio.run(tools.create(run_context(), arguments))  # type: ignore[arg-type]
    return result.is_error, result.text


def test_replace_swaps_the_login_on_the_real_store(tmp_path: Path) -> None:
    """Review of task 634 (finding 2a, probe test_replace_same_username_on_real_store):
    replace created the new row while the old one stood, the unique login index
    refused it, and the owner was told the vault was unavailable."""
    store, helper = _vault(tmp_path)
    old = _seed(store, "ada@example.com")
    browser = FakeBrowser()
    failed, text = _create(_tools(store, browser), "ada@example.com", replace=True)
    assert not failed, text
    entries = asyncio.run(store.list_entries())
    assert [entry.username_hint for entry in entries] == ["ada@example.com"]
    assert entries[0].id != old.id
    _, blob = asyncio.run(store.get(entries[0].id))
    assert json.loads(blob) == {"password": browser.fills[0][1]}
    # The old Keychain item went with its row.
    assert ("delete", old.keychain_account) in helper.calls


def test_a_replace_whose_fill_fails_keeps_the_old_login(tmp_path: Path) -> None:
    """Review of task 634 (finding 2b, probe test_replace_then_fill_fails_loses_old_login):
    with usernames that differ only by case the new row was made, the old one
    deleted before the fill, and a failed fill then removed the new one too,
    leaving the vault without the site's real password."""
    store, helper = _vault(tmp_path)
    old = _seed(store, "Ada@example.com")
    browser = FakeBrowser()
    browser.fail_on = "p1"
    failed, text = _create(_tools(store, browser), "ada@example.com", replace=True)
    assert failed and text == LOGIN_REFUSALS["fill_mismatch"]
    entries = asyncio.run(store.list_entries())
    assert [entry.id for entry in entries] == [old.id]
    _, blob = asyncio.run(store.get(old.id))
    assert blob == OLD_BLOB
    # The staged password's item was taken back: only the old one is left.
    assert asyncio.run(helper.list()) == [old.keychain_account]


def test_a_replace_with_a_case_variant_swaps_both_rows(tmp_path: Path) -> None:
    """Review of task 634 (finding 2b): the case variant is a login of its own in
    the index, so the swap must take the old row out, not leave two."""
    store, _ = _vault(tmp_path)
    _seed(store, "Ada@example.com")
    failed, text = _create(_tools(store, FakeBrowser()), "ada@example.com", replace=True)
    assert not failed, text
    entries = asyncio.run(store.list_entries())
    assert [entry.username_hint for entry in entries] == ["ada@example.com"]


def test_a_login_made_meanwhile_is_a_duplicate_not_an_unavailable_vault(tmp_path: Path) -> None:
    """Review of task 634 (finding 2, "also"): VaultDuplicateEntryError is a
    VaultError, so a login the index refused was reported as vault_unavailable."""
    store, helper = _vault(tmp_path)
    browser = FakeBrowser()
    tools = _tools(store, browser)

    async def racing() -> tuple[bool, str]:
        original = browser.fill_secret

        async def fill_then_race(*args: object, **kwargs: object) -> object:
            outcome = await original(*args, **kwargs)  # type: ignore[arg-type]
            if not await store.list_entries():
                await store.create(
                    kind="password",
                    label="shop.example",
                    blob=OLD_BLOB,
                    host="shop.example",
                    username_hint="ada@example.com",
                    card_brand=None,
                    card_last4=None,
                    source="chrome",
                    now="2026-12-01T00:00:00Z",
                )
            return outcome

        browser.fill_secret = fill_then_race  # type: ignore[method-assign]
        result = await tools.create(
            run_context(), {"username": "ada@example.com", "password_field": "p1"}
        )
        return result.is_error, result.text

    failed, text = asyncio.run(racing())
    assert failed and text == LOGIN_REFUSALS["duplicate"]
    # The filled field was emptied, and only the other login's item is left.
    assert browser.fills[-1] == ("p1", "")
    assert len(asyncio.run(helper.list())) == 1
