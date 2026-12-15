"""browser_create_login cut off by a run Stop (recheck-634-r2, finding 3).

A Stop cancels the run task. Whatever await it lands in, the made password
must not stay in the page or in the Keychain without a vault row.
"""

import asyncio
import json
from pathlib import Path
from typing import cast

from test_create_login import FakeBrowser, FakeStore, _run, _tools  # pyright: ignore[reportPrivateUsage]

from maxd.browser.driver.types import ElementRef
from maxd.store.db import initialize_database
from maxd.vault.entries import VaultEntry
from maxd.vault.store import VaultStore
from support.fake_vault_helper import FakeVaultHelper
from support.waits import HANG_GUARD_SECONDS

ARGS = {"username": "a@x.example", "password_field": "p1", "repeat_field": "p2"}


class HangingBrowser(FakeBrowser):
    """Hangs while the repeat field is filled with the password."""

    def __init__(self) -> None:
        super().__init__()
        self.hanging = asyncio.Event()

    async def fill_secret(
        self,
        run_id: str,
        ref: str,
        expected: ElementRef,
        host: str,
        secret: str,
        expected_url: str,
        live: object,
    ) -> object:
        if ref == "p2" and secret:
            self.hanging.set()
            await asyncio.Event().wait()
        return await super().fill_secret(run_id, ref, expected, host, secret, expected_url, live)


class SlowStore(FakeStore):
    """A commit that finishes only once ``release`` is set, as a thread would."""

    def __init__(self) -> None:
        super().__init__()
        self.committing = asyncio.Event()
        self.release = asyncio.Event()

    async def commit(self, entry: VaultEntry, replacing: VaultEntry | None = None) -> None:
        self.committing.set()
        await self.release.wait()
        await super().commit(entry, replacing)


async def _stop(task: asyncio.Task[object], started: asyncio.Event) -> None:
    await asyncio.wait_for(started.wait(), HANG_GUARD_SECONDS)
    task.cancel()
    try:
        await asyncio.wait_for(task, HANG_GUARD_SECONDS)
    except asyncio.CancelledError:
        return
    raise AssertionError("the Stop was swallowed")


def test_a_stop_during_the_repeat_fill_empties_the_field_and_takes_the_password_back() -> None:
    """Found in recheck-634-r2 (probe
    test_a_stop_during_the_repeat_fill_leaves_the_password_in_the_page): a Stop
    landing in the repeat fill skipped the clean-up, so field 1 kept the made
    password and the staged Keychain item was left with no row."""

    async def go() -> None:
        browser, store = HangingBrowser(), FakeStore()
        tools = _tools(browser=browser, store=store)
        task = asyncio.ensure_future(tools.create(_run(), dict(ARGS)))
        await _stop(cast("asyncio.Task[object]", task), browser.hanging)
        assert browser.fills[-1] == ("p1", "")
        assert all(secret == "" for _, secret in browser.fills[1:])
        assert len(store.discarded) == 1 and store.entries == []

    asyncio.run(go())


def test_a_stop_during_the_commit_keeps_the_login_whole() -> None:
    """Found in recheck-634-r2 (finding 3): the row is written in a thread a Stop
    cannot halt, so the commit is carried to its end and the login is kept, its
    Keychain item with it, instead of being dropped halfway."""

    async def go() -> None:
        browser, store = FakeBrowser(), SlowStore()
        tools = _tools(browser=browser, store=store)
        task = asyncio.ensure_future(tools.create(_run(), dict(ARGS)))
        await asyncio.wait_for(store.committing.wait(), HANG_GUARD_SECONDS)
        task.cancel()
        await asyncio.sleep(0)
        store.release.set()
        try:
            await asyncio.wait_for(task, HANG_GUARD_SECONDS)
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("the Stop was swallowed")
        assert len(store.entries) == 1 and store.discarded == []

    asyncio.run(go())


class HangingHelper(FakeVaultHelper):
    """Stores the item, then hangs before answering, as a helper killed late would."""

    def __init__(self) -> None:
        super().__init__(protocol_version=1)
        self.putting = asyncio.Event()

    async def put(self, account: str, blob: str) -> None:
        await super().put(account, blob)
        self.putting.set()
        await asyncio.Event().wait()


def test_a_stop_while_the_item_is_put_takes_it_back(tmp_path: Path) -> None:
    """Found in recheck-634-r2 (finding 3): a Stop landing while the made password
    was put in the Keychain left the item there with no row and no way to find it."""

    async def go() -> None:
        database = tmp_path / "vault.db"
        initialize_database(database)
        helper = HangingHelper()
        store = VaultStore(database, helper)
        tools = _tools(browser=FakeBrowser(), store=cast(FakeStore, store))
        task = asyncio.ensure_future(tools.create(_run(), dict(ARGS)))
        await _stop(cast("asyncio.Task[object]", task), helper.putting)
        assert await helper.list() == []
        assert await store.list_entries() == []
        assert json.dumps(helper.calls).count('"delete"') == 1

    asyncio.run(go())
