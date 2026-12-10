"""Pairing is an additive migration, with pending credentials kept inactive."""

from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.pairing.sessions import DeviceSessions
from maxd.store import MIGRATIONS, DeviceTokenStore, connect
from maxd.store.local_token import ensure_local_token
from maxd.store.tokens import hash_token


def test_legacy_rows_are_local_and_token_rotation_revokes_them(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    old_token = "old-test-credential"
    with closing(connect(store.database_path)) as db, db:
        _ = db.executescript(MIGRATIONS[0])
        _ = db.execute("PRAGMA user_version=1")
        _ = db.execute(
            "INSERT INTO devices (name, token_hash, created_at) VALUES (?, ?, ?)",
            ("Old Mac", hash_token(old_token), "2026-12-10T00:00:00+00:00"),
        )
    store.initialize()
    old = store.lookup(old_token)
    assert old is not None and old.kind == "local"
    active_paired = store.create_device_token("Phone")
    path = ensure_local_token(store, tmp_path)
    replacement = store.lookup(path.read_text().strip())
    assert replacement is not None and replacement.kind == "local"
    assert store.lookup(old_token) is None
    assert store.verify(active_paired)


def test_pending_access_expires_and_cannot_be_approved_late(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    now = datetime.now(UTC)
    device_id, token = store.create_pending("Phone", "owner@example.test", now)
    assert not store.verify(token)
    pending = store.lookup(token)
    assert pending is not None and pending.kind == "paired"
    assert [row.id for row in store.pending(now)] == [device_id]
    late = now + timedelta(seconds=120)
    assert not store.decide(device_id, allow=True, now=late)
    assert store.pending(late) == []
    assert store.lookup(token) is None


def test_last_seen_is_refreshed_at_most_every_five_minutes(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    device = store.lookup(store.create_device_token("Phone"))
    assert device is not None
    now = datetime.now(UTC)
    sessions = DeviceSessions(store, lambda: now)
    sessions.authenticated(device, now)
    sessions.authenticated(device, now + timedelta(minutes=5))
    assert sessions.last_seen(device.id) == now
    later = now + timedelta(minutes=5, seconds=1)
    sessions.authenticated(device, later)
    assert sessions.last_seen(device.id) == later
