"""Process-local, revocable credentials for a single Max run."""

import re
import secrets
from hashlib import sha256

from maxd.agent.run_context import RunContext

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class RunTokens:
    def __init__(self) -> None:
        self._active: dict[bytes, RunContext] = {}
        self._run_hashes: dict[str, bytes] = {}

    def mint(self, run: RunContext) -> str:
        if run.run_id in self._run_hashes:
            raise ValueError("The run already has a tool token.")
        while True:
            token = secrets.token_urlsafe(32)
            digest = sha256(token.encode("ascii")).digest()
            if digest not in self._active:
                self._active[digest] = run
                self._run_hashes[run.run_id] = digest
                return token

    def resolve(self, token: str) -> RunContext | None:
        if _TOKEN.fullmatch(token) is None:
            return None
        return self._active.get(sha256(token.encode("ascii")).digest())

    def revoke(self, token: str) -> None:
        if _TOKEN.fullmatch(token) is not None:
            run = self._active.pop(sha256(token.encode("ascii")).digest(), None)
            if run is not None:
                self._run_hashes.pop(run.run_id, None)

    def is_live(self, run: RunContext) -> bool:
        digest = self._run_hashes.get(run.run_id)
        return digest is not None and self._active.get(digest) == run
