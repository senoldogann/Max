"""Vault entry rows: metadata in SQLite, values in the Keychain via the helper.

The ``vault_entries`` table (migration 20) holds metadata only; the
secret blob for a row lives in the Keychain under that row's
``keychain_account``. The model-visible ``id`` and the Keychain
account are separate random values with distinct prefixes
(``vault_`` vs ``vault_acct_``), so a leaked ref names nothing in the
Keychain.

Ordering is the whole point of this module: an entry is validated
against the migration CHECKs before any helper call, so a rejected
entry leaves no orphan item; creating then puts the Keychain item
first and the row second, and when the row insert still fails (a
duplicate login) the item just put is deleted again. Deleting
removes the item first, then the row. Neither order is atomic across
the two stores, so every cross-store step journals its intent in
``vault_pending_ops`` first (task 427): a ``put`` row before the item
is put, a ``delete`` row before the item is deleted, each cleared in
the transaction that settles the entry row. A crash in between
leaves the journal behind, and :meth:`VaultStore.reconcile` at the
next start replays exactly that intent. Nothing is ever inferred
from the helper's ``list``: an item or row with no journaled intent
is left alone, so another install sharing the Keychain, a restored
database or a lost item can never be swept away by mistake. A row
whose item is missing without a journaled delete fails closed with
``VaultEntryMissingError``: the row stays, and it is never refilled.
Reads carry the erase generation from when they began, so a read an
owner erase overtook — a fill waiting on the gate, a helper call in
flight — refuses with ``VaultErasedError`` instead of returning what
it read (``docs/privacy.md``).

The store follows the other stores (``GoalStore``, ``PolicyStore``):
a frozen dataclass holding ``database_path``, with each method
opening a short-lived connection. The methods are async — maxd is
asyncio — and the SQLite work runs in ``asyncio.to_thread``, so the
event loop never blocks on the store.
"""

import asyncio
import logging
import re
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from maxd.erase_generation import ERASE_GENERATION
from maxd.store.db import connect
from maxd.vault.entries import (
    COLUMNS,
    ENTRY_ID_PREFIX,
    KEYCHAIN_ACCOUNT_PREFIX,
    VaultEntry,
    VaultEntryKind,
    VaultEntrySource,
    build_entry,
    entry_from_row,
    new_entry_id,
    new_keychain_account,
    row_values,
)
from maxd.vault.errors import (
    UnknownVaultEntryError,
    VaultDuplicateEntryError,
    VaultEntryMissingError,
    VaultErasedError,
    VaultError,
    VaultNotFoundError,
)
from maxd.vault.helper import VaultHelperProtocol

_LOG = logging.getLogger(__name__)

__all__ = [
    "ENTRY_ID_PREFIX",
    "KEYCHAIN_ACCOUNT_PREFIX",
    "VaultEntry",
    "VaultEntryKind",
    "VaultEntrySource",
    "VaultStore",
    "build_entry",
    "new_entry_id",
    "new_keychain_account",
    "refuse_if_erased",
]

#: A real entry id's shape: the prefix plus ``secrets.token_urlsafe(24)``,
#: which is always 32 urlsafe characters. A Keychain account never
#: matches it (its suffix is longer), so the shape is safe to log.
_ENTRY_ID_SHAPE = re.compile(re.escape(ENTRY_ID_PREFIX) + r"[A-Za-z0-9_-]{32}")


@contextmanager
def _connection(path: Path) -> Generator[sqlite3.Connection]:
    with closing(connect(path)) as db, db:
        yield db


def refuse_if_erased(entry_id: str | None, read_at: int | None) -> None:
    """Refuse a vault read an erase overtook, logging one safe line.

    The fill tool rechecks with this immediately before the fill
    lands, so an erase completing after the store's own post-read
    check still refuses (task 637). The log names only an entry id
    with a real id's shape (``None`` for a list, and for anything
    else: the caller's ref is model-supplied and unvalidated here,
    so arbitrary text must not enter the log) and the two
    generations — never a blob, an account or a host. The error
    message names none of them either.
    """
    if not ERASE_GENERATION.moved_since(read_at):
        return
    _LOG.warning(
        "vault_read_after_erase",
        extra={
            "entry_id": (
                entry_id if entry_id is not None and _ENTRY_ID_SHAPE.fullmatch(entry_id) else None
            ),
            "read_at": read_at,
            "generation": ERASE_GENERATION.current(),
        },
    )
    raise VaultErasedError("an erase ran after this vault read began; refusing it")


@dataclass(frozen=True, slots=True)
class VaultStore:
    """The vault_entries rows plus the helper holding their blobs."""

    database_path: Path
    helper: VaultHelperProtocol

    async def create(
        self,
        *,
        kind: VaultEntryKind,
        label: str,
        blob: str,
        host: str | None,
        username_hint: str | None,
        card_brand: str | None,
        card_last4: str | None,
        source: VaultEntrySource,
        now: str,
    ) -> VaultEntry:
        """Store a new entry: :meth:`stage` it, then :meth:`commit` its row."""
        entry = await self.stage(
            kind=kind,
            label=label,
            blob=blob,
            host=host,
            username_hint=username_hint,
            card_brand=card_brand,
            card_last4=card_last4,
            source=source,
            now=now,
        )
        await self.commit(entry)
        return entry

    async def stage(
        self,
        *,
        kind: VaultEntryKind,
        label: str,
        blob: str,
        host: str | None,
        username_hint: str | None,
        card_brand: str | None,
        card_last4: str | None,
        source: VaultEntrySource,
        now: str,
    ) -> VaultEntry:
        """Validate a new entry and put its Keychain item, with no row yet.

        A rejected entry never reaches the helper, so it leaves no
        orphan item. :meth:`commit` adds the row; :meth:`discard`
        takes the item back when the entry is not kept (task 634). A
        caller cancelled while the item is put takes it back too, since
        the item may be in the Keychain by then (recheck-634-r2).
        """
        entry = build_entry(
            kind=kind,
            label=label,
            host=host,
            username_hint=username_hint,
            card_brand=card_brand,
            card_last4=card_last4,
            source=source,
            now=now,
        )
        # Journal the intent before the item exists: a crash after the
        # put leaves the journal, and reconcile takes the item back. A
        # failed put keeps the journal too, since the item may still
        # have landed (a timeout after the helper wrote it).
        await asyncio.to_thread(self._journal, entry.keychain_account, "put", now)
        try:
            await self.helper.put(entry.keychain_account, blob)
        except asyncio.CancelledError:
            if await asyncio.shield(self._forget_item(entry.keychain_account)):
                await asyncio.shield(asyncio.to_thread(self._clear_journal, entry.keychain_account))
            raise
        return entry

    async def _forget_item(self, account: str) -> bool:
        try:
            await self.helper.delete(account)
        except VaultError as error:
            _LOG.warning("vault_staged_item_left", extra={"error": type(error).__name__})
            return False
        return True

    def _journal(self, account: str, op: str, now: str) -> None:
        with _connection(self.database_path) as db:
            db.execute(
                "INSERT OR REPLACE INTO vault_pending_ops (account, op, created_at)"
                " VALUES (?, ?, ?)",
                (account, op, now),
            )

    def _clear_journal(self, account: str) -> None:
        with _connection(self.database_path) as db:
            db.execute("DELETE FROM vault_pending_ops WHERE account = ?", (account,))

    async def commit(self, entry: VaultEntry, replacing: VaultEntry | None = None) -> None:
        """Add a staged entry's row, taking ``replacing``'s row out in one transaction.

        So a login and the one it replaces never both miss, and the
        unique login index never sees both (task 634). The transaction
        also clears the staged entry's ``put`` journal and journals the
        replaced entry's ``delete``. When the row still fails (a
        duplicate login), the staged item is deleted again before the
        typed error surfaces; a cleanup failure never masks that error,
        it leaves the journal for reconcile. The replaced item goes
        last; a failure there likewise leaves its journal behind.
        """
        try:
            await asyncio.to_thread(self._swap, entry, replacing)
        except sqlite3.IntegrityError as error:
            if await self._forget_item(entry.keychain_account):
                await asyncio.to_thread(self._clear_journal, entry.keychain_account)
            raise VaultDuplicateEntryError(
                "a password login already exists for this host and username"
            ) from error
        if replacing is not None:
            try:
                await self.helper.delete(replacing.keychain_account)
            except VaultError as error:
                _LOG.warning("vault_replaced_item_left", extra={"error": type(error).__name__})
            else:
                await asyncio.to_thread(self._clear_journal, replacing.keychain_account)

    async def discard(self, entry: VaultEntry) -> None:
        """Delete a staged entry's Keychain item; its row was never added.

        A failed delete keeps the ``put`` journal, so reconcile takes
        the item back at the next start.
        """
        await self.helper.delete(entry.keychain_account)
        await asyncio.to_thread(self._clear_journal, entry.keychain_account)

    def _swap(self, entry: VaultEntry, replacing: VaultEntry | None) -> None:
        with _connection(self.database_path) as db:
            if replacing is not None:
                db.execute("DELETE FROM vault_entries WHERE id = ?", (replacing.id,))
                db.execute(
                    "INSERT OR REPLACE INTO vault_pending_ops (account, op, created_at)"
                    " VALUES (?, 'delete', ?)",
                    (replacing.keychain_account, entry.created_at),
                )
            db.execute(
                f"INSERT INTO vault_entries ({COLUMNS})"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                row_values(entry),
            )
            db.execute("DELETE FROM vault_pending_ops WHERE account = ?", (entry.keychain_account,))

    async def metadata(self, entry_id: str) -> VaultEntry:
        """One entry's metadata row only; the helper is never touched.

        The fill reads this first, so a host mismatch refuses before
        the gate — and before any secret is read. It is deliberately
        not generation-checked: the caller captures the erase
        generation before this read and the checked ``get`` after
        the gate is what refuses a fill that waited across an erase.
        """
        return await asyncio.to_thread(self._lookup, entry_id)

    async def get(self, entry_id: str, read_at: int | None = None) -> tuple[VaultEntry, str]:
        """One entry and its blob; a row without its item fails closed.

        ``read_at`` is the erase generation when the caller began
        the read (for a fill, before the gate wait, which Ask mode
        can stretch without bound): an erase since then refuses
        before the helper is touched, and again after it answers,
        so a blob fetched across an erase is dropped, never
        returned. ``None`` is an unchecked read.
        """
        refuse_if_erased(entry_id, read_at)
        entry = await asyncio.to_thread(self._lookup, entry_id)
        try:
            blob = await self.helper.get(entry.keychain_account)
        except VaultNotFoundError as error:
            raise VaultEntryMissingError(
                "vault entry has no Keychain item; refusing to refill it"
            ) from error
        refuse_if_erased(entry_id, read_at)
        return entry, blob

    async def delete(self, entry_id: str) -> None:
        """Remove an entry: journal, the Keychain item, then the row.

        Delete is idempotent in the protocol, so a not_found here is
        a helper bug and surfaces instead of being swallowed; the
        journal stays, so reconcile retries the same delete at the
        next start and only then removes the row.
        """
        entry = await asyncio.to_thread(self._lookup, entry_id)
        await asyncio.to_thread(self._journal, entry.keychain_account, "delete", entry.updated_at)
        await self.helper.delete(entry.keychain_account)
        await asyncio.to_thread(self._delete_row, entry_id, entry.keychain_account)

    def _delete_row(self, entry_id: str, account: str) -> None:
        with _connection(self.database_path) as db:
            db.execute("DELETE FROM vault_entries WHERE id = ?", (entry_id,))
            db.execute("DELETE FROM vault_pending_ops WHERE account = ?", (account,))

    async def reconcile(self) -> None:
        """Replay journaled cross-store intent a crash left behind.

        Runs once at startup, before anything can stage a new entry.
        A journaled ``put`` with no row takes its item back; a
        journaled ``delete`` deletes its item (idempotent) and then
        its row. Anything without a journal row is left exactly as
        found. A helper failure deletes nothing for that account and
        keeps its journal for the next start; counts and error types
        are logged, never accounts.
        """
        pending = await asyncio.to_thread(self._pending)
        settled = 0
        for account, op, has_row in pending:
            if op == "put" and has_row:
                # The row landed; only the journal is stale.
                await asyncio.to_thread(self._clear_journal, account)
                settled += 1
                continue
            try:
                await self.helper.delete(account)
            except VaultError as error:
                _LOG.warning(
                    "vault_reconcile_left",
                    extra={"op": op, "error": type(error).__name__},
                )
                continue
            await asyncio.to_thread(self._settle, account, op)
            settled += 1
        if pending:
            _LOG.info(
                "vault_reconcile",
                extra={"pending": len(pending), "settled": settled},
            )

    def _pending(self) -> list[tuple[str, str, bool]]:
        with _connection(self.database_path) as db:
            rows = db.execute(
                "SELECT p.account, p.op,"
                " EXISTS (SELECT 1 FROM vault_entries e"
                " WHERE e.keychain_account = p.account)"
                " FROM vault_pending_ops p ORDER BY p.created_at, p.account"
            ).fetchall()
            return [(account, op, bool(has_row)) for account, op, has_row in rows]

    def _settle(self, account: str, op: str) -> None:
        with _connection(self.database_path) as db:
            if op == "delete":
                db.execute("DELETE FROM vault_entries WHERE keychain_account = ?", (account,))
            db.execute("DELETE FROM vault_pending_ops WHERE account = ?", (account,))

    async def list_entries(self, read_at: int | None = None) -> list[VaultEntry]:
        """Every metadata row, newest first; no blobs.

        ``read_at`` is the erase generation when the caller began
        the read: an erase since then refuses instead of returning
        rows read across it. ``None`` is an unchecked read.
        """
        entries = await asyncio.to_thread(self._list)
        refuse_if_erased(None, read_at)
        return entries

    def _list(self) -> list[VaultEntry]:
        with _connection(self.database_path) as db:
            rows = db.execute(
                f"SELECT {COLUMNS} FROM vault_entries ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
            return [entry_from_row(row) for row in rows]

    def _lookup(self, entry_id: str) -> VaultEntry:
        with _connection(self.database_path) as db:
            row = db.execute(
                f"SELECT {COLUMNS} FROM vault_entries WHERE id = ?", (entry_id,)
            ).fetchone()
            if row is None:
                raise UnknownVaultEntryError(f"no vault entry with id {entry_id}")
            return entry_from_row(row)
