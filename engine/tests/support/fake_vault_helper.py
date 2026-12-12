"""An in-memory vault helper backend for tests.

``FakeVaultHelper`` speaks the same async ops as the real helper
(``VaultHelperProtocol``) over a plain dict, so store tests never
spawn a subprocess. It covers protocol version 1 and
``unsupported_version``, upsert, idempotent delete, list and the
64 KiB blob limit, and records every call in order so tests can
assert on sequencing (for example that a delete reaches the helper
before the row goes away).
"""

import json

from maxd.vault.errors import (
    VaultInvalidRequestError,
    VaultNotFoundError,
    VaultUnsupportedVersionError,
)
from maxd.vault.protocol import VAULT_BLOB_MAX_BYTES

__all__ = ["FakeVaultHelper"]


class FakeVaultHelper:
    """The vault helper protocol backed by a dict; tests only."""

    def __init__(self, *, protocol_version: int) -> None:
        self._items: dict[str, str] = {}
        self._protocol_version = protocol_version
        #: Every call in order, as (op, account); list records ("list", "").
        self.calls: list[tuple[str, str]] = []

    async def get(self, account: str) -> str:
        """The blob stored for ``account``; raises when there is none."""
        self.calls.append(("get", account))
        self._check_version()
        try:
            return self._items[account]
        except KeyError as error:
            raise VaultNotFoundError("no Keychain item exists for this vault entry") from error

    async def put(self, account: str, blob: str) -> None:
        """Store ``blob`` for ``account``, overwriting any existing item."""
        self.calls.append(("put", account))
        self._check_version()
        if len(blob.encode("utf-8")) > VAULT_BLOB_MAX_BYTES:
            raise VaultInvalidRequestError("vault blob is over 64 KiB")
        try:
            parsed = json.loads(blob)
        except ValueError as error:
            raise VaultInvalidRequestError("vault blob is not JSON text") from error
        if not isinstance(parsed, dict):
            raise VaultInvalidRequestError("vault blob is not a JSON object")
        self._items[account] = blob

    async def delete(self, account: str) -> None:
        """Remove the item for ``account``; a missing item is not an error."""
        self.calls.append(("delete", account))
        self._check_version()
        self._items.pop(account, None)

    async def list(self) -> list[str]:
        """The accounts with items, never values."""
        self.calls.append(("list", ""))
        self._check_version()
        return sorted(self._items)

    def drop(self, account: str) -> None:
        """Forget an item without a call, as if the Keychain lost it."""
        self._items.pop(account, None)

    def _check_version(self) -> None:
        if self._protocol_version != 1:
            raise VaultUnsupportedVersionError("the vault helper does not speak protocol version 1")
