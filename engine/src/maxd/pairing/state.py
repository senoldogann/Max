"""Short-lived pairing codes and a shared view of pending approvals."""

import asyncio
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from hmac import compare_digest

from maxd.store.tokens import PAIR_APPROVAL_SECONDS, Device, DeviceTokenStore, hash_token

_LOG = logging.getLogger(__name__)
_CODE_SECONDS = 300
_ATTEMPTS_PER_MINUTE = 8
_MAX_CALLERS = 1024


class InvalidCode(ValueError):
    """The code is incorrect, used, or expired."""


class TooManyAttempts(ValueError):
    """Too many exchange attempts for this caller."""


@dataclass(frozen=True, slots=True)
class _Code:
    digest: str
    expires: datetime


@dataclass(slots=True)
class Pairing:
    store: DeviceTokenStore
    now: Callable[[], datetime]
    code_seconds: float = _CODE_SECONDS
    confirm_seconds: float = PAIR_APPROVAL_SECONDS
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)
    _code: _Code | None = field(default=None, init=False, repr=False)
    _minute: int = field(default=-1, init=False)
    _attempts: dict[str, int] = field(default_factory=dict, init=False, repr=False)
    _timer: asyncio.TimerHandle | None = field(default=None, init=False, repr=False)
    changed: asyncio.Event = field(default_factory=asyncio.Event, init=False, repr=False)

    async def issue(self) -> tuple[str, datetime]:
        async with self._lock:
            code = secrets.token_urlsafe(16)
            expires = self.now() + timedelta(seconds=self.code_seconds)
            self._code = _Code(hash_token(code), expires)
            return code, expires

    def count_attempt(self, caller: str) -> None:
        """Reserve a slot before reading or validating the request body."""
        minute = int(self.now().timestamp()) // 60
        if minute > self._minute:
            self._minute = minute
            self._attempts.clear()
        if caller not in self._attempts and len(self._attempts) >= _MAX_CALLERS:
            raise TooManyAttempts
        attempts = self._attempts.get(caller, 0)
        if attempts >= _ATTEMPTS_PER_MINUTE:
            raise TooManyAttempts
        self._attempts[caller] = attempts + 1

    async def exchange(
        self, code: str, name: str, login: str | None, proof_public_key: str | None
    ) -> tuple[int, str]:
        async with self._lock:
            now = self.now()
            active = self._code
            if active is None or now >= active.expires:
                self._code = None
                raise InvalidCode
            if not compare_digest(active.digest, hash_token(code)):
                raise InvalidCode
            device = self.store.create_pending(
                name, login, now, self.confirm_seconds, proof_public_key
            )
            self._code = None
            self.notify()
            self.resume()
            return device

    def pending(self) -> list[Device]:
        return self.store.pending(self.now())

    def decide(self, device_id: int, allow: bool) -> bool:
        accepted = self.store.decide(device_id, allow, self.now())
        if accepted:
            self.notify()
        self.resume()
        return accepted

    def notify(self) -> None:
        pulse, self.changed = self.changed, asyncio.Event()
        pulse.set()

    def resume(self) -> None:
        """Reap expired records and arm one timer for the next pending device."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        now = self.now()
        if self.store.expire(now):
            self.notify()
        deadlines = [row.pending_until for row in self.store.pending(now)]
        future = [deadline for deadline in deadlines if deadline is not None]
        if future:
            delay = max(0.01, min(future) - now.timestamp())
            self._timer = asyncio.get_running_loop().call_later(delay, self._expire)

    def _expire(self) -> None:
        try:
            self.resume()
        except Exception as error:
            _LOG.warning("pairing_expiry_failed", extra={"error": type(error).__name__})
            self._timer = asyncio.get_running_loop().call_later(1.0, self._expire)

    def close(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._code = None
