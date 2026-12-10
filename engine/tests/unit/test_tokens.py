"""Device tokens are hashed at rest and verified exactly."""

from contextlib import closing
from pathlib import Path

from maxd.store import MIGRATIONS, DeviceTokenStore, connect
from maxd.store.tokens import hash_token


def test_token_round_trip_and_hash_at_rest(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    token = store.create_device_token("test device")

    assert store.verify(token)
    assert not store.verify("wrong")
    assert not store.verify("")

    database_bytes = (tmp_path / "maxd.sqlite3").read_bytes()
    assert token.encode() not in database_bytes
    assert hash_token(token).encode() in database_bytes


def test_migrations_are_idempotent(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    store.initialize()

    with closing(connect(store.database_path)) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    assert version == len(MIGRATIONS)
