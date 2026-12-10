"""Process-local, revocable credentials for a single Max run."""

import re
import secrets
from hashlib import sha256

from maxd.agent.run_context import RunContext

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class RunTokens:
    def __init__(self) -> None:
        self._active: dict[bytes, RunContext] = {}

    def mint(self, run: RunContext) -> str:
        while True:
            token = secrets.token_urlsafe(32)
            digest = sha256(token.encode("ascii")).digest()
            if digest not in self._active:
                self._active[digest] = run
                return token

    def resolve(self, token: str) -> RunContext | None:
        if _TOKEN.fullmatch(token) is None:
            return None
        return self._active.get(sha256(token.encode("ascii")).digest())

    def revoke(self, token: str) -> None:
        if _TOKEN.fullmatch(token) is not None:
            self._active.pop(sha256(token.encode("ascii")).digest(), None)
