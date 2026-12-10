"""Read provider API keys without exposing them to the application or its logs."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path

_KEYCHAIN_ITEM_NOT_FOUND = 44


class SecretReadError(RuntimeError):
    """The backing store failed, without carrying its raw output or value."""

    def __init__(self, exit_code: int | None, error_type: str | None) -> None:
        self.exit_code = exit_code
        self.error_type = error_type
        reason = f"exit code {exit_code}" if exit_code is not None else error_type
        super().__init__(f"Keychain read failed ({reason}).")


class Secrets:
    """Resolve environment-injected keys or read the local Max Keychain item."""

    def __init__(self, environment: Mapping[str, str], keychain_executable: Path | None) -> None:
        self._environment = environment
        self._keychain_executable = keychain_executable

    @classmethod
    def system(cls) -> Secrets:
        executable = Path("/usr/bin/security") if sys.platform == "darwin" else None
        return cls(os.environ, executable)

    async def get(self, account: str, env_name: str) -> str | None:
        if key := self._environment.get(env_name, "").strip():
            return key
        if self._keychain_executable is None:
            raise SecretReadError(None, "KeychainUnavailable")
        try:
            process = await asyncio.create_subprocess_exec(
                str(self._keychain_executable),
                "find-generic-password",
                "-s",
                "Max",
                "-a",
                account,
                "-w",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as error:
            raise SecretReadError(None, type(error).__name__) from None
        try:
            data, _ = await asyncio.wait_for(process.communicate(), timeout=5)
        except (OSError, TimeoutError, asyncio.CancelledError) as error:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            raise SecretReadError(None, type(error).__name__) from None
        if process.returncode == _KEYCHAIN_ITEM_NOT_FOUND:
            return None
        if process.returncode != 0:
            raise SecretReadError(process.returncode, None)
        try:
            key = data.decode().strip()
        except UnicodeDecodeError as error:
            raise SecretReadError(None, type(error).__name__) from None
        if not key:
            raise SecretReadError(None, "EmptyKeychainValue")
        return key
