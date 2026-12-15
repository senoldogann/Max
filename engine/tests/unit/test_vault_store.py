"""Vault store: metadata rows plus the helper holding the blobs.

The store's ordering rules are the point: an entry is validated
before any helper call, a duplicate login deletes the item it just
put, delete removes the Keychain item first, then the row, and a row
whose item is missing fails closed — the row stays and is never
refilled.
"""

import asyncio
import logging
import sqlite3
from pathlib import Path

import pytest

from maxd.erase_generation import ERASE_GENERATION
from maxd.store import initialize_database
from maxd.vault.errors import (
    UnknownVaultEntryError,
    VaultDuplicateEntryError,
    VaultEntryMissingError,
    VaultErasedError,
    VaultInvalidEntryError,
    VaultInvalidRequestError,
    VaultNotFoundError,
    VaultUnsupportedVersionError,
)
from maxd.vault.store import (
    ENTRY_ID_PREFIX,
    KEYCHAIN_ACCOUNT_PREFIX,
    VaultEntry,
    VaultEntryKind,
    VaultStore,
    build_entry,
)
from support.fake_vault_helper import FakeVaultHelper

_BLOB = '{"password": "hunter2"}'
_NOW = "2026-12-12T04:30:00+00:00"
_NOW_LATER = "2026-12-12T04:31:00+00:00"


@pytest.fixture()
def store(tmp_path: Path) -> tuple[VaultStore, FakeVaultHelper]:
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = FakeVaultHelper(protocol_version=1)
    return VaultStore(database_path, helper), helper


async def _create_password(
    vault: VaultStore,
    *,
    label: str,
    host: str,
    username_hint: str | None,
    now: str,
) -> VaultEntry:
    return await vault.create(
        kind="password",
        label=label,
        blob=_BLOB,
        host=host,
        username_hint=username_hint,
        card_brand=None,
        card_last4=None,
        source="owner",
        now=now,
    )


class _OrderCheckingFake(FakeVaultHelper):
    """Fails if the row is gone before the helper delete runs."""

    def __init__(self, database_path: Path) -> None:
        super().__init__(protocol_version=1)
        self._database_path = database_path

    async def delete(self, account: str) -> None:
        with sqlite3.connect(self._database_path) as connection:
            row = connection.execute(
                "SELECT id FROM vault_entries WHERE keychain_account = ?",
                (account,),
            ).fetchone()
        assert row is not None, "row went away before the helper delete"
        await super().delete(account)


class _EraseAdvancingFake(FakeVaultHelper):
    """Advances the erase generation inside get, as an erase landing
    while the helper read is in flight would."""

    async def get(self, account: str) -> str:
        _ = ERASE_GENERATION.advance()
        return await super().get(account)


class _DeleteFailsFake(FakeVaultHelper):
    """A helper that answers delete with not_found: a helper bug."""

    async def delete(self, account: str) -> None:
        self.calls.append(("delete", account))
        raise VaultNotFoundError("no Keychain item exists for this vault entry")


def test_create_and_get_round_trip(store: tuple[VaultStore, FakeVaultHelper]) -> None:
    vault, _helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        assert entry.created_at == _NOW
        found, blob = await vault.get(entry.id)
        assert found == entry
        assert blob == _BLOB

    asyncio.run(scenario())


def test_id_and_keychain_account_are_distinct_with_distinct_prefixes(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    vault, _helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        assert entry.id.startswith(ENTRY_ID_PREFIX)
        assert entry.keychain_account.startswith(KEYCHAIN_ACCOUNT_PREFIX)
        assert entry.id != entry.keychain_account

    asyncio.run(scenario())


def test_ids_and_accounts_are_unique(store: tuple[VaultStore, FakeVaultHelper]) -> None:
    vault, _helper = store

    async def scenario() -> None:
        first = await _create_password(
            vault, label="One", host="one.example", username_hint=None, now=_NOW
        )
        second = await _create_password(
            vault, label="Two", host="two.example", username_hint=None, now=_NOW
        )
        assert first.id != second.id
        assert first.keychain_account != second.keychain_account

    asyncio.run(scenario())


def test_delete_removes_the_item_before_the_row(tmp_path: Path) -> None:
    """The row must still exist when the helper delete runs."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = _OrderCheckingFake(database_path)
    vault = VaultStore(database_path, helper)

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        await vault.delete(entry.id)
        assert helper.calls[-1] == ("delete", entry.keychain_account)
        assert await vault.list_entries() == []

    asyncio.run(scenario())


def test_get_fails_closed_when_the_item_is_missing(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    vault, helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        helper.drop(entry.keychain_account)
        with pytest.raises(VaultEntryMissingError):
            await vault.get(entry.id)
        # The row stays, and a second read still fails closed: never refilled.
        assert [row.id for row in await vault.list_entries()] == [entry.id]
        with pytest.raises(VaultEntryMissingError):
            await vault.get(entry.id)

    asyncio.run(scenario())


def test_delete_with_a_missing_item_still_removes_the_row(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    vault, helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        helper.drop(entry.keychain_account)
        await vault.delete(entry.id)
        assert await vault.list_entries() == []

    asyncio.run(scenario())


def test_unknown_entry_is_a_typed_error(store: tuple[VaultStore, FakeVaultHelper]) -> None:
    vault, _helper = store

    async def scenario() -> None:
        with pytest.raises(UnknownVaultEntryError):
            await vault.get("vault_no_such_entry")
        with pytest.raises(UnknownVaultEntryError):
            await vault.delete("vault_no_such_entry")

    asyncio.run(scenario())


def test_list_entries_returns_metadata_newest_first(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    vault, _helper = store

    async def scenario() -> None:
        first = await _create_password(
            vault, label="One", host="one.example", username_hint=None, now=_NOW
        )
        second = await _create_password(
            vault, label="Two", host="two.example", username_hint=None, now=_NOW_LATER
        )
        assert [row.id for row in await vault.list_entries()] == [second.id, first.id]

    asyncio.run(scenario())


def test_rejected_entry_makes_no_helper_call(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    """t3's review of patch 245: validation runs before any helper call."""
    vault, helper = store

    async def scenario() -> None:
        with pytest.raises(VaultInvalidEntryError):
            await vault.create(
                kind="card",
                label="Card",
                blob=_BLOB,
                host="example.com",
                username_hint="owner",
                card_brand=None,
                card_last4="4242",
                source="owner",
                now=_NOW,
            )
        with pytest.raises(VaultInvalidEntryError):
            await _create_password(
                vault, label="Bad host", host="Example.COM", username_hint=None, now=_NOW
            )
        assert helper.calls == []
        assert await vault.list_entries() == []

    asyncio.run(scenario())


def test_duplicate_login_deletes_the_item_it_just_put(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    """t3's review of patch 245: a failed insert leaves no orphan item."""
    vault, helper = store

    async def scenario() -> None:
        first = await _create_password(
            vault, label="One", host="example.com", username_hint="owner", now=_NOW
        )
        before = await helper.list()
        with pytest.raises(VaultDuplicateEntryError):
            await _create_password(
                vault, label="Two", host="example.com", username_hint="owner", now=_NOW
            )
        assert await helper.list() == before
        assert [row.id for row in await vault.list_entries()] == [first.id]

    asyncio.run(scenario())


def test_delete_surfaces_a_not_found_from_the_helper(tmp_path: Path) -> None:
    """t3's review of patch 245: delete is idempotent, so not_found is a bug."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = _DeleteFailsFake(protocol_version=1)
    vault = VaultStore(database_path, helper)

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        with pytest.raises(VaultNotFoundError):
            await vault.delete(entry.id)
        assert [row.id for row in await vault.list_entries()] == [entry.id]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "kind,host,username_hint,card_brand,card_last4",
    [
        ("card", "example.com", None, None, "4242"),
        ("password", None, None, None, None),
        ("password", "Example.COM", None, None, None),
        ("password", "example.com:8443", None, None, None),
        ("card", None, "owner", None, "4242"),
        ("card", None, None, None, None),
        ("card", None, None, None, "42x2"),
        ("card", None, None, "store", "4242"),
        ("address", None, None, None, "4242"),
    ],
)
def test_build_entry_rejects_what_migration_20_rejects(
    kind: VaultEntryKind,
    host: str | None,
    username_hint: str | None,
    card_brand: str | None,
    card_last4: str | None,
) -> None:
    """build_entry mirrors the migration 20 CHECKs (t3 review of patch 245)."""
    with pytest.raises(VaultInvalidEntryError):
        build_entry(
            kind=kind,
            label="Entry",
            host=host,
            username_hint=username_hint,
            card_brand=card_brand,
            card_last4=card_last4,
            source="owner",
            now=_NOW,
        )


def test_build_entry_accepts_valid_cards_and_addresses() -> None:
    card = build_entry(
        kind="card",
        label="Card",
        host=None,
        username_hint=None,
        card_brand="visa",
        card_last4="4242",
        source="owner",
        now=_NOW,
    )
    assert card.card_last4 == "4242"
    address = build_entry(
        kind="address",
        label="Home",
        host=None,
        username_hint=None,
        card_brand=None,
        card_last4=None,
        source="owner",
        now=_NOW,
    )
    assert address.kind == "address"


def test_fake_helper_covers_version_upsert_and_limits() -> None:
    async def scenario() -> None:
        helper = FakeVaultHelper(protocol_version=2)
        with pytest.raises(VaultUnsupportedVersionError):
            await helper.get("acct-one")
        helper = FakeVaultHelper(protocol_version=1)
        await helper.put("acct-one", _BLOB)
        await helper.put("acct-one", '{"password": "changed"}')
        assert await helper.get("acct-one") == '{"password": "changed"}'
        await helper.delete("acct-one")
        await helper.delete("acct-one")
        assert await helper.list() == []
        big = '{"password": "' + "x" * (64 * 1024) + '"}'
        with pytest.raises(VaultInvalidRequestError):
            await helper.put("acct-big", big)

    asyncio.run(scenario())


class _DeleteToggleFake(FakeVaultHelper):
    """Delete fails while ``fail_delete`` is set, then works again."""

    def __init__(self) -> None:
        super().__init__(protocol_version=1)
        self.fail_delete = False

    async def delete(self, account: str) -> None:
        if self.fail_delete:
            self.calls.append(("delete", account))
            raise VaultNotFoundError("no Keychain item exists for this vault entry")
        await super().delete(account)


def test_reconcile_removes_a_staged_item_a_crash_left_behind(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    """Task 427: crash between the Keychain put and the row insert."""
    vault, helper = store

    async def scenario() -> None:
        await vault.stage(
            kind="password",
            label="Example",
            blob=_BLOB,
            host="example.com",
            username_hint=None,
            card_brand=None,
            card_last4=None,
            source="owner",
            now=_NOW,
        )
        assert len(await helper.list()) == 1
        await vault.reconcile()
        assert await helper.list() == []
        assert await vault.list_entries() == []

    asyncio.run(scenario())


def test_reconcile_finishes_a_delete_a_crash_left_behind(tmp_path: Path) -> None:
    """Task 427: crash between the item delete and the row delete."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = _DeleteToggleFake()
    vault = VaultStore(database_path, helper)

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        # The item goes, then the process dies before the row does: the
        # journaled delete intent is all that remains to replay.
        helper.drop(entry.keychain_account)
        helper.fail_delete = True
        with pytest.raises(VaultNotFoundError):
            await vault.delete(entry.id)
        assert [row.id for row in await vault.list_entries()] == [entry.id]
        helper.fail_delete = False
        await vault.reconcile()
        assert await vault.list_entries() == []
        assert await helper.list() == []

    asyncio.run(scenario())


def test_reconcile_deletes_nothing_while_the_helper_is_unavailable(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    """Task 427: a locked or missing helper must not lose the journal."""
    vault, helper = store

    async def scenario() -> None:
        await vault.stage(
            kind="password",
            label="Example",
            blob=_BLOB,
            host="example.com",
            username_hint=None,
            card_brand=None,
            card_last4=None,
            source="owner",
            now=_NOW,
        )
        unavailable = VaultStore(vault.database_path, FakeVaultHelper(protocol_version=2))
        await unavailable.reconcile()
        assert len(await helper.list()) == 1
        await vault.reconcile()
        assert await helper.list() == []

    asyncio.run(scenario())


def test_reconcile_keeps_a_row_without_its_item_when_nothing_was_journaled(
    store: tuple[VaultStore, FakeVaultHelper],
) -> None:
    """Task 427: external Keychain loss stays fail-closed and visible."""
    vault, helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        await helper.put("someone_elses_account", _BLOB)
        helper.drop(entry.keychain_account)
        await vault.reconcile()
        assert [row.id for row in await vault.list_entries()] == [entry.id]
        assert await helper.list() == ["someone_elses_account"]
        with pytest.raises(VaultEntryMissingError):
            await vault.get(entry.id)

    asyncio.run(scenario())


def test_get_refuses_a_read_begun_before_an_erase(
    store: tuple[VaultStore, FakeVaultHelper], caplog: pytest.LogCaptureFixture
) -> None:
    """Task 637: a fill that waited on the gate across an erase read
    the secret anyway; the stale generation must refuse before the
    helper is touched, log one safe line, and a fresh capture after
    the erase must work again."""
    vault, helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        read_at = ERASE_GENERATION.current()
        _ = ERASE_GENERATION.advance()
        with (
            caplog.at_level(logging.WARNING, logger="maxd.vault.store"),
            pytest.raises(VaultErasedError),
        ):
            await vault.get(entry.id, read_at=read_at)
        assert ("get", entry.keychain_account) not in helper.calls
        records = [r for r in caplog.records if r.getMessage() == "vault_read_after_erase"]
        assert len(records) == 1
        assert records[0].__dict__["entry_id"] == entry.id
        assert records[0].__dict__["read_at"] == read_at
        assert records[0].__dict__["generation"] == read_at + 1
        assert "hunter2" not in caplog.text
        assert entry.keychain_account not in caplog.text
        assert "example.com" not in caplog.text
        # Positive controls: a fresh capture and an unchecked read work.
        found, blob = await vault.get(entry.id, read_at=ERASE_GENERATION.current())
        assert (found, blob) == (entry, _BLOB)
        assert await vault.get(entry.id) == (entry, _BLOB)

    asyncio.run(scenario())


def test_duplicate_cleanup_failure_still_surfaces_the_duplicate(tmp_path: Path) -> None:
    """Task 427: a failed cleanup delete must not mask the duplicate."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = _DeleteToggleFake()
    vault = VaultStore(database_path, helper)

    async def scenario() -> None:
        first = await _create_password(
            vault, label="One", host="example.com", username_hint="owner", now=_NOW
        )
        helper.fail_delete = True
        with pytest.raises(VaultDuplicateEntryError):
            await _create_password(
                vault, label="Two", host="example.com", username_hint="owner", now=_NOW
            )
        helper.fail_delete = False
        await vault.reconcile()
        assert await helper.list() == [first.keychain_account]
        assert [row.id for row in await vault.list_entries()] == [first.id]

    asyncio.run(scenario())


def test_reconcile_removes_a_replaced_item_left_by_a_failed_delete(
    tmp_path: Path,
) -> None:
    """Task 427: the replaced login's item goes at the next start."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = _DeleteToggleFake()
    vault = VaultStore(database_path, helper)

    async def scenario() -> None:
        first = await _create_password(
            vault, label="One", host="example.com", username_hint="owner", now=_NOW
        )
        second = await vault.stage(
            kind="password",
            label="Two",
            blob=_BLOB,
            host="example.com",
            username_hint="owner",
            card_brand=None,
            card_last4=None,
            source="owner",
            now=_NOW_LATER,
        )
        helper.fail_delete = True
        await vault.commit(second, replacing=first)
        assert sorted(await helper.list()) == sorted(
            [first.keychain_account, second.keychain_account]
        )
        helper.fail_delete = False
        await vault.reconcile()
        assert await helper.list() == [second.keychain_account]
        assert [row.id for row in await vault.list_entries()] == [second.id]

    asyncio.run(scenario())


def test_get_drops_a_blob_fetched_across_an_erase(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Task 637: an erase landing while the helper read is in flight
    must drop the blob it fetched, not return it."""
    database_path = tmp_path / "vault.db"
    initialize_database(database_path)
    helper = _EraseAdvancingFake(protocol_version=1)
    vault = VaultStore(database_path, helper)

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        with (
            caplog.at_level(logging.WARNING, logger="maxd.vault.store"),
            pytest.raises(VaultErasedError),
        ):
            await vault.get(entry.id, read_at=ERASE_GENERATION.current())
        # The helper was reached; its blob went no further.
        assert ("get", entry.keychain_account) in helper.calls
        records = [r for r in caplog.records if r.getMessage() == "vault_read_after_erase"]
        assert len(records) == 1
        assert "hunter2" not in caplog.text
        assert entry.keychain_account not in caplog.text

    asyncio.run(scenario())


def test_list_entries_refuses_a_read_begun_before_an_erase(
    store: tuple[VaultStore, FakeVaultHelper], caplog: pytest.LogCaptureFixture
) -> None:
    """Task 637: rows read across an erase are refused, not returned;
    a current generation and an unchecked list still work."""
    vault, _helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        read_at = ERASE_GENERATION.current()
        _ = ERASE_GENERATION.advance()
        with (
            caplog.at_level(logging.WARNING, logger="maxd.vault.store"),
            pytest.raises(VaultErasedError),
        ):
            await vault.list_entries(read_at=read_at)
        records = [r for r in caplog.records if r.getMessage() == "vault_read_after_erase"]
        assert len(records) == 1
        assert records[0].__dict__["entry_id"] is None
        assert "hunter2" not in caplog.text
        assert entry.keychain_account not in caplog.text
        assert [row.id for row in await vault.list_entries(read_at=ERASE_GENERATION.current())] == [
            entry.id
        ]
        assert [row.id for row in await vault.list_entries()] == [entry.id]

    asyncio.run(scenario())


def test_refused_read_logs_no_caller_supplied_ref(
    store: tuple[VaultStore, FakeVaultHelper], caplog: pytest.LogCaptureFixture
) -> None:
    """Task 637 adversarial review, low 3: the refused-read log named
    the caller's entry id before any lookup validated it, so arbitrary
    model text could enter the log. Only a ref with a real entry id's
    shape (``vault_`` plus 32 urlsafe characters) may be logged;
    anything else logs ``None``."""
    vault, helper = store

    async def scenario() -> None:
        entry = await _create_password(
            vault, label="Example", host="example.com", username_hint=None, now=_NOW
        )
        read_at = ERASE_GENERATION.current()
        _ = ERASE_GENERATION.advance()
        bogus_refs = [
            "arbitrary model text " + "A" * 300,
            "vault_" + "A" * 300,
            entry.keychain_account,
        ]
        with caplog.at_level(logging.WARNING, logger="maxd.vault.store"):
            for bogus in bogus_refs:
                with pytest.raises(VaultErasedError):
                    await vault.get(bogus, read_at=read_at)
        records = [r for r in caplog.records if r.getMessage() == "vault_read_after_erase"]
        assert len(records) == len(bogus_refs)
        assert all(r.__dict__["entry_id"] is None for r in records)
        for bogus in bogus_refs:
            assert bogus not in caplog.text
        assert helper.calls == [("put", entry.keychain_account)]

    asyncio.run(scenario())
