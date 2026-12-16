"""Typed vault errors: one class per helper error code, plus transport failures.

A helper error object maps to exactly one exception class by its ``error``
code; a helper that cannot be reached, exits non-zero, times out or
answers with a malformed reply is ``VaultUnavailableError``. No vault
error ever carries a value, a blob or anything that names a secret: the
messages name the account only through the caller's opaque id, never
the secret itself.

A metadata row whose Keychain item is gone is ``VaultEntryMissingError``:
the store fails closed, keeps the row and never refills it. A read that
began before an owner erase is ``VaultErasedError``: the blob, if one was
already fetched, is dropped instead of returned.
"""

from maxd.vault.protocol import VaultErrorCode

__all__ = [
    "UnknownVaultEntryError",
    "VaultDeniedError",
    "VaultDuplicateEntryError",
    "VaultEntitlementMissingError",
    "VaultEntryMissingError",
    "VaultErasedError",
    "VaultError",
    "VaultInternalError",
    "VaultInvalidEntryError",
    "VaultInvalidRequestError",
    "VaultLockedError",
    "VaultNotFoundError",
    "VaultUnavailableError",
    "VaultUnsupportedVersionError",
    "error_for_code",
]


class VaultError(Exception):
    """A vault operation failed; the message never carries a secret value."""


class VaultUnavailableError(VaultError):
    """The helper could not be reached or answered badly (no fallback)."""


class VaultNotFoundError(VaultError):
    """No Keychain item exists for the account."""


class VaultInvalidRequestError(VaultError):
    """The request was malformed, or the blob was not JSON or over 64 KiB."""


class VaultUnsupportedVersionError(VaultError):
    """The helper does not speak protocol version 1."""


class VaultLockedError(VaultError):
    """The Keychain is locked (before the first unlock)."""


class VaultDeniedError(VaultError):
    """Keychain access was denied or the owner cancelled."""


class VaultDuplicateEntryError(VaultError):
    """A password login already exists for this host and username."""


class VaultEntitlementMissingError(VaultError):
    """The helper lacks the Keychain entitlement."""


class VaultInternalError(VaultError):
    """The helper failed for a reason it did not classify."""


class VaultInvalidEntryError(VaultError):
    """The entry fails the migration 20 CHECKs; nothing was stored."""


class VaultEntryMissingError(VaultError):
    """A metadata row exists but its Keychain item is gone; fail closed."""


class VaultErasedError(VaultError):
    """An erase ran after the read began; nothing read is returned."""


class UnknownVaultEntryError(VaultError):
    """No metadata row exists for the entry id."""


_ERROR_TYPES: dict[VaultErrorCode, type[VaultError]] = {
    "not_found": VaultNotFoundError,
    "invalid_request": VaultInvalidRequestError,
    "unsupported_version": VaultUnsupportedVersionError,
    "locked": VaultLockedError,
    "denied": VaultDeniedError,
    "entitlement_missing": VaultEntitlementMissingError,
    "internal": VaultInternalError,
}

_MESSAGES: dict[VaultErrorCode, str] = {
    "not_found": "no Keychain item exists for this vault entry",
    "invalid_request": "the vault request was malformed or the blob too large",
    "unsupported_version": "the vault helper does not speak protocol version 1",
    "locked": "the Keychain is locked; unlock the Mac and retry",
    "denied": "Keychain access was denied for the vault helper",
    "entitlement_missing": "the vault helper lacks its Keychain entitlement",
    "internal": "the vault helper failed with an internal error",
}


def error_for_code(code: VaultErrorCode, *, osstatus: int | None) -> VaultError:
    """The typed error for one helper error code.

    ``osstatus`` is the helper's numeric status, or None; it is safe to
    quote because it is only a number.
    """
    message = _MESSAGES[code]
    if osstatus is not None:
        message = f"{message} (osstatus {osstatus})"
    return _ERROR_TYPES[code](message)
