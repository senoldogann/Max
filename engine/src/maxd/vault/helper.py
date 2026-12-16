"""Vault helper wire client, dormant without an explicit starter.

Production has no caller-verified helper transport yet (task 309). An
ambient path cannot supply one. Missing transport, a non-zero exit, a
malformed reply and a timeout mean unavailable without fallback.

The client sends one JSON object over stdin and awaits the reply without
blocking the engine. A timeout kills and reaps the process. Logs carry
operation and exit metadata only, never request or response contents.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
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


type VaultProcessStarter = Callable[[], Awaitable[asyncio.subprocess.Process]]


class VaultHelper:
    """A thin subprocess adapter speaking the helper protocol (see ``protocol``)."""

    def __init__(self, *, timeout: float, start: VaultProcessStarter | None = None) -> None:
        self._timeout = timeout
        self._start = start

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
        if self._start is None:
            raise VaultUnavailableError("vault helper has no verified caller channel")
        payload = (json.dumps(request) + "\n").encode("utf-8")
        try:
            process = await self._start()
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
