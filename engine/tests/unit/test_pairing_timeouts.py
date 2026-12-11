"""Pairing timeouts follow their configured windows, not the production ones."""

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from maxd.pairing.state import InvalidCode, Pairing
from maxd.store import DeviceTokenStore


class _Clock:
    def __init__(self) -> None:
        self.at = datetime.now(UTC)

    def now(self) -> datetime:
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)


def _pairing(tmp_path: Path, clock: _Clock, **kwargs: float) -> tuple[Pairing, DeviceTokenStore]:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    return Pairing(store, clock.now, **kwargs), store


def test_code_expires_after_configured_seconds(tmp_path: Path) -> None:
    clock = _Clock()
    pairing, _ = _pairing(tmp_path, clock, code_seconds=5)

    async def check() -> None:
        try:
            code, expires = await pairing.issue()
            assert expires == clock.now() + timedelta(seconds=5)
            clock.advance(5)
            with pytest.raises(InvalidCode):
                await pairing.exchange(code, "Phone", None, None)
        finally:
            pairing.close()

    asyncio.run(check())


def test_pending_device_expires_after_configured_confirm(tmp_path: Path) -> None:
    clock = _Clock()
    pairing, store = _pairing(tmp_path, clock, code_seconds=60, confirm_seconds=5)

    async def check() -> None:
        try:
            code, _ = await pairing.issue()
            device_id, _ = await pairing.exchange(code, "Phone", None, None)
            assert [row.id for row in store.pending(clock.now())] == [device_id]
            clock.advance(5)
            assert store.pending(clock.now()) == []
            assert not pairing.decide(device_id, allow=True)
        finally:
            pairing.close()

    asyncio.run(check())


def test_defaults_match_the_production_windows(tmp_path: Path) -> None:
    clock = _Clock()
    pairing, store = _pairing(tmp_path, clock)

    async def check() -> None:
        try:
            _, expires = await pairing.issue()
            assert expires == clock.now() + timedelta(seconds=300)
            code, _ = await pairing.issue()
            device_id, _ = await pairing.exchange(code, "Phone", None, None)
            assert [row.id for row in store.pending(clock.now() + timedelta(seconds=119))] == [
                device_id
            ]
            assert store.pending(clock.now() + timedelta(seconds=120)) == []
        finally:
            pairing.close()

    asyncio.run(check())
