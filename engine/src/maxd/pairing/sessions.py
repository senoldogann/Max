"""Per-device live state shared by the two HTTP listeners."""

import asyncio
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from maxd.store.tokens import Device, DeviceTokenStore


@dataclass(slots=True)
class DeviceSessions:
    store: DeviceTokenStore
    now: Callable[[], datetime]
    _seen: dict[int, datetime] = field(default_factory=dict, init=False)
    _watchers: dict[int, set[asyncio.Event]] = field(default_factory=dict, init=False)

    def authenticated(self, device: Device, now: datetime) -> None:
        previous = self._seen.get(device.id)
        if previous is None or now - previous > timedelta(minutes=5):
            self._seen[device.id] = now

    def last_seen(self, device_id: int) -> datetime | None:
        return self._seen.get(device_id)

    @contextmanager
    def watch(self, device_id: int) -> Generator[asyncio.Event]:
        """Install the stream's stop signal, checking for a prior revocation."""
        closed = asyncio.Event()
        if not self.store.active(device_id):
            closed.set()
            yield closed
            return
        watchers = self._watchers.setdefault(device_id, set())
        watchers.add(closed)
        try:
            yield closed
        finally:
            watchers.discard(closed)
            if not watchers:
                self._watchers.pop(device_id, None)

    def revoke(self, device_id: int) -> None:
        for signal in self._watchers.pop(device_id, ()):
            signal.set()
        self._seen.pop(device_id, None)
