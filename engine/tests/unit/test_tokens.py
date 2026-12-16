"""Device tokens are hashed at rest and verified exactly."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from maxd.store import DeviceTokenStore, connect
from maxd.store.device_proof import encode_base64url
from maxd.store.migrations import known_count
from maxd.store.tokens import hash_token


def _key_text() -> str:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return encode_base64url(der)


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
    assert version == known_count()


def _device_key(store: DeviceTokenStore, device_id: int) -> tuple[str | None, str | None]:
    with sqlite3.connect(store.database_path) as connection:
        row = connection.execute(
            "SELECT revoked_at, proof_public_key FROM devices WHERE id = ?", (device_id,)
        ).fetchone()
    assert row is not None
    return row[0], row[1]


def test_local_token_rotation_clears_the_proof_key(tmp_path: Path) -> None:
    """Rotating the local identity revokes the old row and its proof key."""
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    key_text = _key_text()
    local = store.lookup(store.replace_local_token("mac-app"))
    assert local is not None
    assert store.set_proof_key(local.id, key_text)
    store.replace_local_token("mac-app")
    revoked_at, key = _device_key(store, local.id)
    assert revoked_at is not None and key is None


def test_revoke_other_locals_clears_the_proof_key(tmp_path: Path) -> None:
    """Retiring stale local rows revokes them and clears their proof keys."""
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    key_text = _key_text()
    current = store.lookup(store.replace_local_token("mac-app"))
    assert current is not None
    assert store.set_proof_key(current.id, key_text)
    with closing(connect(store.database_path)) as db, db:
        cursor = db.execute(
            "INSERT INTO devices (name, token_hash, created_at, kind, proof_public_key)"
            " VALUES (?, ?, ?, 'local', ?)",
            ("stale", hash_token("stale-token"), datetime.now(UTC).isoformat(), key_text),
        )
        stale_id = cursor.lastrowid
    assert stale_id is not None
    store.revoke_other_locals(current.id)
    revoked_at, key = _device_key(store, stale_id)
    assert revoked_at is not None and key is None
    assert _device_key(store, current.id) == (None, key_text)
