"""Per-schedule hook secrets in the ``Max`` Keychain service.

One generic-password item per schedule, account ``hook:{schedule_id}``,
beside the provider keys and the APNs key that already live there.
The secret is never in the database and never in a log: reads and
deletes name only the account, and the write feeds the value to
``security`` on stdin (its interactive mode) so it never sits in a
process argument list either. Interactive mode does not reliably
report failure through its exit code, so a write is verified by
reading the item back and comparing in constant time.

Off macOS there is no Keychain: every operation raises
``HookSecretError`` and the routes answer 503, rather than falling
back to a file. Tests inject a fake store instead.
"""

import asyncio
import base64
import hmac
import re
import secrets
import shlex
import sys
from contextlib import suppress
from pathlib import Path
from typing import Protocol

_SERVICE = "Max"
_ITEM_NOT_FOUND = 44
_TIMEOUT_SECONDS = 5.0
#: What may ride inside the interactive ``security`` command line on
#: stdin: schedule ids are uuid hex and generated secrets are
#: urlsafe-base64, so anything wider is refused instead of quoted.
_SAFE_WORD = re.compile(r"[A-Za-z0-9._:-]+")


class HookSecretError(RuntimeError):
    """The secret store failed, without carrying any secret value."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(f"Hook secret store failed ({reason}).")


class HookSecretStore(Protocol):
    """Where hook secrets live; the Keychain on the Mac, a fake in tests."""

    async def get(self, schedule_id: str) -> str | None:
        """The schedule's secret, or None when the hook is not set up."""
        ...

    async def put(self, schedule_id: str, secret: str) -> None:
        """Store ``secret`` for the schedule, replacing any previous one."""
        ...

    async def delete(self, schedule_id: str) -> None:
        """Remove the schedule's secret; a missing one is not an error."""
        ...

    async def exists(self, schedule_id: str) -> bool:
        """Whether the schedule has a secret, without reading its value."""
        ...


def new_hook_secret() -> str:
    """A fresh hook secret: 256 bits, urlsafe, shown to the owner once."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode().rstrip("=")


def _account(schedule_id: str) -> str:
    return f"hook:{schedule_id}"


class KeychainHookSecrets:
    """Hook secrets through ``/usr/bin/security``, like the provider keys."""

    def __init__(self, executable: Path | None) -> None:
        self._executable = executable

    @classmethod
    def system(cls) -> "KeychainHookSecrets":
        executable = Path("/usr/bin/security") if sys.platform == "darwin" else None
        return cls(executable)

    async def get(self, schedule_id: str) -> str | None:
        code, data = await self._run(
            ["find-generic-password", "-s", _SERVICE, "-a", _account(schedule_id), "-w"],
            None,
        )
        if code == _ITEM_NOT_FOUND:
            return None
        if code != 0:
            raise HookSecretError(f"exit code {code}")
        try:
            secret = data.decode().strip()
        except UnicodeDecodeError as error:
            raise HookSecretError(type(error).__name__) from None
        if not secret:
            raise HookSecretError("empty value")
        return secret

    async def put(self, schedule_id: str, secret: str) -> None:
        account = _account(schedule_id)
        if _SAFE_WORD.fullmatch(account) is None or _SAFE_WORD.fullmatch(secret) is None:
            raise HookSecretError("unsafe account or secret")
        command = (
            "add-generic-password -U"
            f" -s {shlex.quote(_SERVICE)} -a {shlex.quote(account)}"
            f" -w {shlex.quote(secret)}\n"
        ).encode()
        code, _ = await self._run(["-i"], command)
        if code != 0:
            raise HookSecretError(f"exit code {code}")
        stored = await self.get(schedule_id)
        if stored is None or not hmac.compare_digest(stored, secret):
            raise HookSecretError("write not verified")

    async def exists(self, schedule_id: str) -> bool:
        if self._executable is None:
            # No Keychain on this platform: the hook is simply off,
            # so schedule reads degrade instead of failing.
            return False
        code, _ = await self._run(
            ["find-generic-password", "-s", _SERVICE, "-a", _account(schedule_id)],
            None,
        )
        if code == 0:
            return True
        if code == _ITEM_NOT_FOUND:
            return False
        raise HookSecretError(f"exit code {code}")

    async def delete(self, schedule_id: str) -> None:
        code, _ = await self._run(
            ["delete-generic-password", "-s", _SERVICE, "-a", _account(schedule_id)],
            None,
        )
        if code not in (0, _ITEM_NOT_FOUND):
            raise HookSecretError(f"exit code {code}")

    async def _run(self, arguments: list[str], stdin: bytes | None) -> tuple[int, bytes]:
        if self._executable is None:
            raise HookSecretError("keychain unavailable")
        try:
            process = await asyncio.create_subprocess_exec(
                str(self._executable),
                *arguments,
                stdin=asyncio.subprocess.PIPE if stdin is not None else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as error:
            raise HookSecretError(type(error).__name__) from None
        try:
            data, _ = await asyncio.wait_for(
                process.communicate(input=stdin), timeout=_TIMEOUT_SECONDS
            )
        except (OSError, TimeoutError, asyncio.CancelledError) as error:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            raise HookSecretError(type(error).__name__) from None
        return process.returncode or 0, data
