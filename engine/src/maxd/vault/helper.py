"""The vault helper client: one async subprocess invocation per request.

The helper is a signed binary inside Max.app; MaxAgent passes its path
in ``MAX_VAULT_HELPER_PATH`` (read at call time). Each call writes
exactly one JSON object to the helper's stdin, closes stdin, reads
stdout until EOF and requires exit code 0 and exactly one JSON object
in the reply. Values never appear in argv, and no request, response or
log line ever carries a value or a blob: logs carry only the op, the
exit code and stderr's byte count, never stderr's text.

Every helper error code maps to a typed exception (see ``errors``);
a missing or empty path, a non-zero exit, a malformed reply or a
timeout is ``VaultUnavailableError``. There is no fallback and no
in-memory cache of values.

The client is async throughout: maxd is asyncio, so the subprocess
runs through ``asyncio.create_subprocess_exec`` and never blocks the
event loop. On a timeout the process is killed and awaited before
the timeout surfaces.
"""

import asyncio
import contextlib
import json
import logging
import os
from typing import Protocol, cast

from maxd.vault.errors import (
    VaultError,
    VaultInvalidRequestError,
    VaultUnavailableError,
    error_for_code,
)
from maxd.vault.protocol import (
    VAULT_BLOB_MAX_BYTES,
    VAULT_ERROR_CODES,
    VAULT_HELPER_PATH_ENV,
    VaultErrorCode,
)

_LOGGER = logging.getLogger(__name__)

__all__ = ["VaultHelper", "VaultHelperProtocol"]


class VaultHelperProtocol(Protocol):
    """The ops the store needs, shared by the real helper and the test fake."""

    async def get(self, account: str) -> str:
        """The blob stored for ``account``; raises when there is none."""
        ...

    async def put(self, account: str, blob: str) -> None:
        """Store ``blob`` for ``account``, overwriting any existing item."""
        ...

    async def delete(self, account: str) -> None:
        """Remove the item for ``account``; a missing item is not an error."""
        ...

    async def list(self) -> list[str]:
        """The accounts with items, never values."""
        ...


class VaultHelper:
    """A thin subprocess adapter speaking the helper protocol (see ``protocol``)."""

    def __init__(self, *, timeout: float) -> None:
        self._timeout = timeout

    async def get(self, account: str) -> str:
        """The blob stored for ``account``."""
        reply = await self._invoke({"v": 1, "op": "get", "account": account})
        if reply.get("ok") is True:
            blob = reply.get("blob")
            if isinstance(blob, str):
                return blob
            raise VaultUnavailableError("vault helper returned a get reply without a blob")
        raise _error_from_reply(reply)

    async def put(self, account: str, blob: str) -> None:
        """Store ``blob`` for ``account``, overwriting any existing item."""
        if len(blob.encode("utf-8")) > VAULT_BLOB_MAX_BYTES:
            raise VaultInvalidRequestError("vault blob is over 64 KiB")
        reply = await self._invoke({"v": 1, "op": "put", "account": account, "blob": blob})
        if reply.get("ok") is True:
            return
        raise _error_from_reply(reply)

    async def delete(self, account: str) -> None:
        """Remove the item for ``account``; a missing item is not an error."""
        reply = await self._invoke({"v": 1, "op": "delete", "account": account})
        if reply.get("ok") is True:
            return
        raise _error_from_reply(reply)

    async def list(self) -> list[str]:
        """The accounts with items, never values."""
        reply = await self._invoke({"v": 1, "op": "list"})
        if reply.get("ok") is True:
            accounts = reply.get("accounts")
            if isinstance(accounts, list):
                items = cast(list[object], accounts)
                if all(isinstance(account, str) for account in items):
                    return cast(list[str], items)
            raise VaultUnavailableError("vault helper returned a list reply without accounts")
        raise _error_from_reply(reply)

    async def _invoke(self, request: dict[str, object]) -> dict[str, object]:
        """One helper invocation; returns the parsed reply object."""
        path = os.environ.get(VAULT_HELPER_PATH_ENV, "")
        if not path:
            raise VaultUnavailableError(
                "vault helper path is not set (MAX_VAULT_HELPER_PATH is missing or empty)"
            )
        payload = (json.dumps(request) + "\n").encode("utf-8")
        try:
            process = await asyncio.create_subprocess_exec(
                path,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as error:
            raise VaultUnavailableError(f"vault helper could not start: {error}") from error
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(input=payload), timeout=self._timeout
            )
        except BaseException as error:
            # A timeout or a cancelled caller must not leave the helper
            # running with a request on its stdin.
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
            await process.wait()
            if isinstance(error, TimeoutError):
                raise VaultUnavailableError("vault helper timed out") from error
            raise
        # stderr is diagnostics only: log its byte count, never its text.
        _LOGGER.debug(
            "vault helper finished",
            extra={
                "op": request.get("op"),
                "exit_code": process.returncode,
                "stderr_bytes": len(stderr),
            },
        )
        if process.returncode != 0:
            raise VaultUnavailableError(f"vault helper exited {process.returncode}")
        try:
            parsed: object = json.loads(stdout.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as error:
            raise VaultUnavailableError("vault helper returned a malformed reply") from error
        if not isinstance(parsed, dict):
            raise VaultUnavailableError("vault helper returned a malformed reply")
        reply = cast(dict[str, object], parsed)
        if reply.get("v") != 1 or "ok" not in reply:
            raise VaultUnavailableError("vault helper returned a malformed reply")
        return reply


def _error_from_reply(reply: dict[str, object]) -> VaultError:
    """The typed error for a helper error reply, or unavailable when it is malformed."""
    code = reply.get("error")
    osstatus = reply.get("osstatus")
    if not isinstance(code, str) or code not in VAULT_ERROR_CODES:
        return VaultUnavailableError("vault helper returned an unknown error code")
    if osstatus is not None and not isinstance(osstatus, int):
        return VaultUnavailableError("vault helper returned a malformed error reply")
    return error_for_code(cast(VaultErrorCode, code), osstatus=osstatus)
