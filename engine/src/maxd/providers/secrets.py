"""Read provider API keys without exposing them to the application or its logs."""

from __future__ import annotations

import asyncio
import contextlib
import os
import sys
from collections.abc import Mapping


class Secrets:
    """Resolve environment-injected keys or read the local Max Keychain item."""

    def __init__(self, environment: Mapping[str, str]) -> None:
        self._environment = environment

    @classmethod
    def system(cls) -> Secrets:
        return cls(os.environ)

    async def get(self, account: str, env_name: str) -> str | None:
        if key := self._environment.get(env_name, "").strip():
            return key
        if sys.platform != "darwin":
            return None
        try:
            process = await asyncio.create_subprocess_exec(
                "/usr/bin/security",
                "find-generic-password",
                "-s",
                "Max",
                "-a",
                account,
                "-w",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            return None
        try:
            data, _ = await asyncio.wait_for(process.communicate(), timeout=5)
        except (TimeoutError, asyncio.CancelledError) as error:
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            return None
        if process.returncode != 0:
            return None
        try:
            return data.decode().strip() or None
        except UnicodeDecodeError:
            return None
