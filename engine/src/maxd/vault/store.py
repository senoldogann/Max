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
removes the item first, then the row, so a crash between the two
leaves an orphan item the list-based sweep can find, never a row
without its item. A row whose item is missing fails closed with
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
import secrets
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from maxd.erase_generation import ERASE_GENERATION
from maxd.store.db import connect
from maxd.vault.errors import (
    UnknownVaultEntryError,
    VaultDuplicateEntryError,
    VaultEntryMissingError,
    VaultErasedError,
    VaultInvalidEntryError,
    VaultNotFoundError,
)
from maxd.vault.helper import VaultHelperProtocol

__all__ = [
    "VaultEntry",
    "VaultEntryKind",
    "VaultEntrySource",
    "VaultStore",
    "build_entry",
    "new_entry_id",
    "new_keychain_account",
    "refuse_if_erased",
]

_LOGGER = logging.getLogger(__name__)

type VaultEntryKind = Literal["password", "card", "address", "personal_info"]
type VaultEntrySource = Literal["chrome", "owner"]

#: The prefix of the model-visible entry id, distinct from the account prefix.
ENTRY_ID_PREFIX = "vault_"
#: The prefix of the Keychain account, distinct from the entry id prefix.
KEYCHAIN_ACCOUNT_PREFIX = "vault_acct_"

#: A real entry id's shape: the prefix plus ``secrets.token_urlsafe(24)``,
#: which is always 32 urlsafe characters. A Keychain account never
#: matches it (its suffix is longer), so the shape is safe to log.
_ENTRY_ID_SHAPE = re.compile(re.escape(ENTRY_ID_PREFIX) + r"[A-Za-z0-9_-]{32}")

#: Card brands the migration 20 CHECK knows; anything else is rejected.
_CARD_BRANDS = (
    "visa",
    "mastercard",
    "amex",
    "discover",
    "jcb",
    "diners",
    "unionpay",
    "maestro",
    "mir",
    "troy",
)

#: The characters a canonical host may carry (migration 20 CHECK).
_HOST_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789.-")

_COLUMNS = (
    "id, kind, label, host, username_hint, card_brand, card_last4,"
    " source, keychain_account, created_at, updated_at, last_used_at"
)


@dataclass(frozen=True, slots=True)
class VaultEntry:
    """One metadata row; the secret blob is never in this object."""

    id: str
    kind: VaultEntryKind
    label: str
    host: str | None
    username_hint: str | None
    card_brand: str | None
    card_last4: str | None
    source: VaultEntrySource
    keychain_account: str
    created_at: str
    updated_at: str
    last_used_at: str | None


def new_entry_id() -> str:
    """A fresh model-visible entry id; never equal to its Keychain account."""
    return ENTRY_ID_PREFIX + secrets.token_urlsafe(24)


def new_keychain_account() -> str:
    """A fresh Keychain account; never equal to the entry id."""
    return KEYCHAIN_ACCOUNT_PREFIX + secrets.token_urlsafe(24)


def _is_canonical_host(host: str) -> bool:
    """The migration 20 host CHECK: lowercase ASCII, no port, no scheme."""
    return (
        1 <= len(host) <= 253
        and host == host.lower()
        and not host.startswith(".")
        and not host.endswith(".")
        and all(char in _HOST_CHARS for char in host)
    )


def _validate_entry(
    *,
    kind: VaultEntryKind,
    host: str | None,
    username_hint: str | None,
    card_brand: str | None,
    card_last4: str | None,
    source: VaultEntrySource,
) -> None:
    """The migration 20 CHECKs, in Python, before any helper call."""
    if kind not in ("password", "card", "address", "personal_info"):
        raise VaultInvalidEntryError(f"unknown vault entry kind: {kind}")
    if source not in ("chrome", "owner"):
        raise VaultInvalidEntryError(f"unknown vault entry source: {source}")
    if kind == "password":
        if host is None:
            raise VaultInvalidEntryError("password entries need a host")
        if not _is_canonical_host(host):
            raise VaultInvalidEntryError("password host is not canonical")
    elif host is not None:
        raise VaultInvalidEntryError("only password entries carry a host")
    if username_hint is not None and kind != "password":
        raise VaultInvalidEntryError("only password entries carry a username hint")
    if kind == "card":
        if (
            card_last4 is None
            or len(card_last4) != 4
            or not card_last4.isascii()
            or not card_last4.isdigit()
        ):
            raise VaultInvalidEntryError("card entries need a four-digit last4")
        if card_brand is not None and card_brand not in _CARD_BRANDS:
            raise VaultInvalidEntryError(f"unknown card brand: {card_brand}")
    elif card_brand is not None or card_last4 is not None:
        raise VaultInvalidEntryError("only card entries carry card fields")


def build_entry(
    *,
    kind: VaultEntryKind,
    label: str,
    host: str | None,
    username_hint: str | None,
    card_brand: str | None,
    card_last4: str | None,
    source: VaultEntrySource,
    now: str,
) -> VaultEntry:
    """A new entry with fresh ids; pure — the caller passes ``now``."""
    _validate_entry(
        kind=kind,
        host=host,
        username_hint=username_hint,
        card_brand=card_brand,
        card_last4=card_last4,
        source=source,
    )
    return VaultEntry(
        id=new_entry_id(),
        kind=kind,
        label=label,
        host=host,
        username_hint=username_hint,
        card_brand=card_brand,
        card_last4=card_last4,
        source=source,
        keychain_account=new_keychain_account(),
        created_at=now,
        updated_at=now,
        last_used_at=None,
    )


def _row_values(entry: VaultEntry) -> tuple[object, ...]:
    return (
        entry.id,
        entry.kind,
        entry.label,
        entry.host,
        entry.username_hint,
        entry.card_brand,
        entry.card_last4,
        entry.source,
        entry.keychain_account,
        entry.created_at,
        entry.updated_at,
        entry.last_used_at,
    )


type _VaultRow = tuple[
    str,
    str,
    str,
    str | None,
    str | None,
    str | None,
    str | None,
    str,
    str,
    str,
    str,
    str | None,
]


def _entry_from_row(row: _VaultRow) -> VaultEntry:
    (
        entry_id,
        kind,
        label,
        host,
        username_hint,
        card_brand,
        card_last4,
        source,
        keychain_account,
        created_at,
        updated_at,
        last_used_at,
    ) = row
    return VaultEntry(
        id=entry_id,
        kind=cast(VaultEntryKind, kind),
        label=label,
        host=host,
        username_hint=username_hint,
        card_brand=card_brand,
        card_last4=card_last4,
        source=cast(VaultEntrySource, source),
        keychain_account=keychain_account,
        created_at=created_at,
        updated_at=updated_at,
        last_used_at=last_used_at,
    )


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
    _LOGGER.warning(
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
        """Store a new entry: validated first, then the item, then the row.

        A rejected entry never reaches the helper, so it leaves no
        orphan item. When the row insert still fails (a duplicate
        login), the item just put is deleted again before the typed
        error surfaces.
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
        await self.helper.put(entry.keychain_account, blob)
        try:
            await asyncio.to_thread(self._insert, entry)
        except sqlite3.IntegrityError as error:
            await self.helper.delete(entry.keychain_account)
            raise VaultDuplicateEntryError(
                "a password login already exists for this host and username"
            ) from error
        return entry

    def _insert(self, entry: VaultEntry) -> None:
        with _connection(self.database_path) as db:
            db.execute(
                f"INSERT INTO vault_entries ({_COLUMNS})"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                _row_values(entry),
            )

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
        """Remove an entry: the Keychain item first, then the row.

        Delete is idempotent in the protocol, so a not_found here is
        a helper bug and surfaces instead of being swallowed.
        """
        entry = await asyncio.to_thread(self._lookup, entry_id)
        await self.helper.delete(entry.keychain_account)
        await asyncio.to_thread(self._delete_row, entry_id)

    def _delete_row(self, entry_id: str) -> None:
        with _connection(self.database_path) as db:
            db.execute("DELETE FROM vault_entries WHERE id = ?", (entry_id,))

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
                f"SELECT {_COLUMNS} FROM vault_entries ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
            return [_entry_from_row(row) for row in rows]

    def _lookup(self, entry_id: str) -> VaultEntry:
        with _connection(self.database_path) as db:
            row = db.execute(
                f"SELECT {_COLUMNS} FROM vault_entries WHERE id = ?", (entry_id,)
            ).fetchone()
            if row is None:
                raise UnknownVaultEntryError(f"no vault entry with id {entry_id}")
            return _entry_from_row(row)
