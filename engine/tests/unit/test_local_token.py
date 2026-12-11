"""The Mac app's local token file: created once, private, replaced when it stops verifying."""

import stat
from pathlib import Path

from maxd.store.local_token import ensure_local_token
from maxd.store.tokens import DeviceTokenStore


def test_the_local_token_is_created_private_and_reused(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()

    path = ensure_local_token(store, tmp_path)
    token = path.read_text(encoding="utf-8").strip()
    assert store.verify(token)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600

    assert ensure_local_token(store, tmp_path) == path
    assert path.read_text(encoding="utf-8").strip() == token


def test_a_token_that_no_longer_verifies_is_replaced(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    stale = tmp_path / "local-device-token"
    stale.write_text("not-a-real-token\n", encoding="utf-8")

    path = ensure_local_token(store, tmp_path)
    token = path.read_text(encoding="utf-8").strip()
    assert token != "not-a-real-token"
    assert store.verify(token)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_the_local_device_takes_the_computer_name_until_the_owner_renames_it(
    tmp_path: Path,
) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    ensure_local_token(store, tmp_path)

    store.set_local_name("Senol's MacBook Pro")
    (local,) = [device for device in store.list_active() if device.kind == "local"]
    assert local.name == "Senol's MacBook Pro"
    assert not local.name_set_by_owner

    assert store.rename(local.id, "Studio Mac")
    store.set_local_name("Senol's MacBook Pro")
    (renamed,) = [device for device in store.list_active() if device.kind == "local"]
    assert renamed.name == "Studio Mac"
    assert renamed.name_set_by_owner
    assert not store.rename(9999, "Nobody")
