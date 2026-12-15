"""Helper protocol: the JSON shapes maxd and the vault helper speak.

The helper is a signed binary inside Max.app (vault 2). MaxAgent passes
its path in exactly one environment variable,
``MAX_VAULT_HELPER_PATH``. If the variable is missing or empty, or the
helper exits non-zero, the vault is unavailable: a typed error, no
fallback, and no in-memory cache of values.

Transport
---------
One helper invocation per request. The engine writes exactly one JSON
object (a single line) to the helper's stdin, closes stdin, reads
stdout until EOF, and requires exit code 0 and exactly one JSON object
in the reply. Values never appear in argv, and no request, response or
log line ever carries a value: only the opaque ``account`` and the
opaque ``blob`` travel, and the blob is never logged.

Every request and every response carries ``"v": 1``. A request with an
unknown ``v`` gets ``{"v": 1, "ok": false, "error":
"unsupported_version", "osstatus": null}``.

Requests
--------
get::

    {"v": 1, "op": "get", "account": "<keychain_account>"}

put (an upsert: it overwrites an existing account)::

    {"v": 1, "op": "put", "account": "<keychain_account>", "blob": "<JSON text>"}

delete (idempotent: a missing item returns ``{"v": 1, "ok": true}``,
so a crash between the item delete and the row delete can be
retried)::

    {"v": 1, "op": "delete", "account": "<keychain_account>"}

list (the accounts only, never values; for uninstall. It is never used
to sweep orphans: cross-store intent is journaled in SQLite instead,
see ``vault/store.py``, task 427)::

    {"v": 1, "op": "list"}

Responses
---------
get success::

    {"v": 1, "ok": true, "blob": "<JSON text>"}

put and delete success::

    {"v": 1, "ok": true}

list success::

    {"v": 1, "ok": true, "accounts": ["<keychain_account>", ...]}

error (the helper understood the request but could not serve it)::

    {"v": 1, "ok": false, "error": "<code>", "osstatus": <int or null>}

Error codes: ``not_found`` (no Keychain item for the account),
``invalid_request`` (malformed JSON, unknown ``op``, missing field, a
``blob`` that is not JSON text, or a blob over 64 KiB),
``unsupported_version`` (unknown request ``v``), ``locked``
(``errSecInteractionNotAllowed`` before the first unlock), ``denied``
(``errSecAuthFailed`` / ``errSecUserCanceled``), ``entitlement_missing``
(``-34018``), and ``internal``. The engine maps every code to a typed
error with an actionable message. A non-zero exit or a malformed reply
is still ``unavailable``.

Framing
-------
stdout carries exactly one UTF-8 JSON object; diagnostics go to
stderr, and the engine logs only stderr's byte count and the exit
code, never its text; the blob is at most 64 KiB, larger is
``invalid_request``; the engine timeout is mandatory, 10 s, and a
timeout means unavailable; the helper checks that the blob parses as
a JSON object but never interprets its fields.

Blob
----
The blob is JSON text the helper stores opaquely; it checks that the
blob parses as a JSON object but never interprets its fields. It is
the one JSON object holding an entry's secret value(s). Its top-level
keys depend on the entry kind:

password: ``{"password": "<value>"}``.
card: ``{"number": "<value>", "expiry": "<MM/YY>", "cvc": "<value>",
"name": "<cardholder>"}``.
address: ``{"lines": ["<line>", ...], "city": "<city>",
"postal_code": "<code>", "country": "<country>"}``.
personal_info: ``{"name": "<value>", "email": "<value>",
"phone": "<value>", "date_of_birth": "<YYYY-MM-DD>"}``.

Every field inside a blob is optional except ``password`` for a
password entry and ``number`` for a card entry; the engine fills only
the fields the entry carries, and the helper writes exactly the blob
it was given.
"""

from typing import Literal, TypedDict, get_args

#: The one environment variable carrying the helper path, set by
#: MaxAgent. Missing or empty means the vault is unavailable.
VAULT_HELPER_PATH_ENV = "MAX_VAULT_HELPER_PATH"

#: Largest blob the helper accepts, in bytes; larger is invalid_request.
VAULT_BLOB_MAX_BYTES = 64 * 1024

#: Mandatory engine timeout for one helper invocation, in seconds;
#: a timeout means the vault is unavailable.
VAULT_HELPER_TIMEOUT_SECONDS = 10

#: Error codes a helper error object may carry, as a literal type.
#: The tuple below derives from this literal, so the two cannot drift.
VaultErrorCode = Literal[
    "not_found",
    "invalid_request",
    "unsupported_version",
    "locked",
    "denied",
    "entitlement_missing",
    "internal",
]

#: Error codes a helper error object may carry (see the module docstring).
VAULT_ERROR_CODES: tuple[str, ...] = get_args(VaultErrorCode)


class VaultGetRequest(TypedDict):
    """{"v": 1, "op": "get", "account": "<keychain_account>"}."""

    v: Literal[1]
    op: Literal["get"]
    account: str


class VaultPutRequest(TypedDict):
    """{"v": 1, "op": "put", "account": "<keychain_account>", "blob": "<JSON text>"}."""

    v: Literal[1]
    op: Literal["put"]
    account: str
    blob: str


class VaultDeleteRequest(TypedDict):
    """{"v": 1, "op": "delete", "account": "<keychain_account>"}."""

    v: Literal[1]
    op: Literal["delete"]
    account: str


class VaultListRequest(TypedDict):
    """{"v": 1, "op": "list"} — the accounts only, never values."""

    v: Literal[1]
    op: Literal["list"]


class VaultGetResponse(TypedDict):
    """{"v": 1, "ok": true, "blob": "<JSON text>"} — the get success shape."""

    v: Literal[1]
    ok: Literal[True]
    blob: str


class VaultOkResponse(TypedDict):
    """{"v": 1, "ok": true} — the put and delete success shape."""

    v: Literal[1]
    ok: Literal[True]


class VaultListResponse(TypedDict):
    """{"v": 1, "ok": true, "accounts": [...]} — the list success shape."""

    v: Literal[1]
    ok: Literal[True]
    accounts: list[str]


class VaultErrorResponse(TypedDict):
    """{"v": 1, "ok": false, "error": "<code>", "osstatus": <int or null>}."""

    v: Literal[1]
    ok: Literal[False]
    error: VaultErrorCode
    osstatus: int | None


VaultRequest = VaultGetRequest | VaultPutRequest | VaultDeleteRequest | VaultListRequest
VaultResponse = VaultGetResponse | VaultOkResponse | VaultListResponse | VaultErrorResponse

__all__ = [
    "VAULT_BLOB_MAX_BYTES",
    "VAULT_ERROR_CODES",
    "VAULT_HELPER_PATH_ENV",
    "VAULT_HELPER_TIMEOUT_SECONDS",
    "VaultDeleteRequest",
    "VaultErrorCode",
    "VaultErrorResponse",
    "VaultGetRequest",
    "VaultGetResponse",
    "VaultListRequest",
    "VaultListResponse",
    "VaultOkResponse",
    "VaultPutRequest",
    "VaultRequest",
    "VaultResponse",
]
