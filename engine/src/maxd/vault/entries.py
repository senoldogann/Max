"""Vault entry metadata: the row, its ids and the migration 20 CHECKs, as pure code.

Split out of :mod:`maxd.vault.store` (task 634), which re-exports every
public name, so the store module keeps only the SQLite and helper work.
"""

import secrets
from dataclasses import dataclass
from typing import Literal, cast

from maxd.vault.errors import VaultInvalidEntryError

__all__ = [
    "COLUMNS",
    "ENTRY_ID_PREFIX",
    "KEYCHAIN_ACCOUNT_PREFIX",
    "VaultEntry",
    "VaultEntryKind",
    "VaultEntrySource",
    "build_entry",
    "entry_from_row",
    "new_entry_id",
    "new_keychain_account",
    "row_values",
]

type VaultEntryKind = Literal["password", "card", "address", "personal_info"]
type VaultEntrySource = Literal["chrome", "owner"]

#: The prefix of the model-visible entry id, distinct from the account prefix.
ENTRY_ID_PREFIX = "vault_"
#: The prefix of the Keychain account, distinct from the entry id prefix.
KEYCHAIN_ACCOUNT_PREFIX = "vault_acct_"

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

COLUMNS = (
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


def row_values(entry: VaultEntry) -> tuple[object, ...]:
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


def entry_from_row(row: _VaultRow) -> VaultEntry:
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
