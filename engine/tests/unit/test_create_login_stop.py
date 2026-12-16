"""browser_create_login cut off by a run Stop (recheck-634-r2, finding 3).

A Stop cancels the run task. Whatever await it lands in, the made password
must not stay in the page or in the Keychain without a vault row.
"""

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

from test_create_login import FakeBrowser, FakeRuns, FakeStore, _run, _tools  # pyright: ignore[reportPrivateUsage]

from maxd.browser.driver.types import ElementRef
from maxd.store.db import initialize_database
from maxd.vault.entries import VaultEntry
from maxd.vault.errors import VaultDuplicateEntryError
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


class DuplicateStore(SlowStore):
    """A commit that the unique login index refuses, once ``release`` is set."""

    async def commit(self, entry: VaultEntry, replacing: VaultEntry | None = None) -> None:
        self.committing.set()
        await self.release.wait()
        raise VaultDuplicateEntryError("taken")


class HangingClearBrowser(FakeBrowser):
    """Hangs while the repeat field is being emptied, until ``release`` is set."""

    def __init__(self) -> None:
        super().__init__()
        self.hanging = asyncio.Event()
        self.release = asyncio.Event()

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
        if ref == "p2" and not secret and not self.hanging.is_set():
            self.hanging.set()
            await self.release.wait()
        return await super().fill_secret(run_id, ref, expected, host, secret, expected_url, live)


async def _wait_cancelled(task: "asyncio.Future[object]") -> None:
    try:
        await asyncio.wait_for(task, HANG_GUARD_SECONDS)
    except asyncio.CancelledError:
        return
    raise AssertionError("the Stop was swallowed")


def test_a_stop_while_a_refused_commit_is_cleaned_up_still_empties_every_field() -> None:
    """Found in recheck-634-r3 (must-fix 2): the clean-up after a refused commit was
    not shielded, so a Stop landing while the repeat field was emptied left the
    made password in field 1 and never took the staged item back."""

    async def go() -> None:
        browser, store = HangingClearBrowser(), DuplicateStore()
        store.release.set()
        tools = _tools(browser=browser, store=store)
        task = asyncio.ensure_future(tools.create(_run(), dict(ARGS)))
        await asyncio.wait_for(browser.hanging.wait(), HANG_GUARD_SECONDS)
        task.cancel()
        await asyncio.sleep(0)
        browser.release.set()
        await _wait_cancelled(cast("asyncio.Future[object]", task))
        await asyncio.wait_for(_until(lambda: store.discarded != []), HANG_GUARD_SECONDS)
        assert browser.fills[-1] == ("p1", "")
        assert len(store.discarded) == 1 and store.entries == []

    asyncio.run(go())


def test_a_second_stop_during_a_refused_commit_still_cleans_up() -> None:
    """Found in recheck-634-r3 (must-fix 2): a second cancel while the commit was
    awaited after the first one skipped the clean-up, leaving both fields filled."""

    async def go() -> None:
        browser, store = FakeBrowser(), DuplicateStore()
        tools = _tools(browser=browser, store=store)
        task = asyncio.ensure_future(tools.create(_run(), dict(ARGS)))
        await asyncio.wait_for(store.committing.wait(), HANG_GUARD_SECONDS)
        task.cancel()
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0)
        store.release.set()
        await _wait_cancelled(cast("asyncio.Future[object]", task))
        await asyncio.wait_for(_until(lambda: store.discarded != []), HANG_GUARD_SECONDS)
        assert browser.fills[-2:] == [("p2", ""), ("p1", "")]
        assert len(store.discarded) == 1

    asyncio.run(go())


def test_a_stop_after_the_commit_still_records_the_login() -> None:
    """Found in recheck-634-r3 (nit 2): a Stop that landed in the commit kept the
    login but skipped its trail event, so the made login left no record."""

    async def go() -> None:
        store, runs = SlowStore(), FakeRuns()
        tools = _tools(browser=FakeBrowser(), store=store, runs=runs)
        task = asyncio.ensure_future(tools.create(_run(), dict(ARGS)))
        await asyncio.wait_for(store.committing.wait(), HANG_GUARD_SECONDS)
        task.cancel()
        await asyncio.sleep(0)
        store.release.set()
        await _wait_cancelled(cast("asyncio.Future[object]", task))
        await asyncio.wait_for(_until(lambda: runs.events != []), HANG_GUARD_SECONDS)
        assert len(store.entries) == 1 and len(runs.events) == 1

    asyncio.run(go())


async def _until(done: Callable[[], bool]) -> None:
    while not done():
        await asyncio.sleep(0.001)
