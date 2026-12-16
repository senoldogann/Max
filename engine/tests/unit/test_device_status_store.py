"""Every store reader that decides on a device follows its status (task 520).

One real migrated store with one row per status: active, waiting (holding a
proof key and a push token), expired but not reaped yet (holding both), and
revoked. Deadlines sit far from the wall clock, because proof verification
reads its own clock inside the transaction by design.
"""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from maxd.approvals.types import ApprovalRequest
from maxd.pairing.sessions import DeviceSessions
from maxd.store import ConversationStore, DeviceTokenStore, RunStore, connect
from maxd.store.approval_credential import any_proof_key_registered, decision_credential
from maxd.store.approvals import ApprovalStore
from maxd.store.device_proof import (
    DeviceProof,
    DeviceProofError,
    canonical_proof_bytes,
    encode_base64url,
    verify_and_consume_proof,
)
from maxd.store.policy import PolicyStore
from maxd.store.tokens import PAIR_APPROVAL_SECONDS

_NOW = datetime.now(UTC)
_TOKEN = "apns-shared-token"


@dataclass(frozen=True, slots=True)
class _Rows:
    store: DeviceTokenStore
    active: int
    waiting: int
    expired: int
    revoked: int
    waiting_key: ec.EllipticCurvePrivateKey
    expired_key: ec.EllipticCurvePrivateKey


def _key() -> tuple[ec.EllipticCurvePrivateKey, str]:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return private, encode_base64url(der)


def _push(store: DeviceTokenStore, device_id: int, token: str) -> None:
    """Give a row a push token directly: no setter stores one on a waiting row."""
    with closing(connect(store.database_path)) as db, db:
        db.execute(
            "UPDATE devices SET push_token=?, push_environment='sandbox' WHERE id=?",
            (token, device_id),
        )


def _rows(tmp_path: Path) -> _Rows:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    store.initialize()
    active = store.lookup(store.create_device_token("Active"))
    revoked = store.lookup(store.create_device_token("Revoked"))
    assert active is not None and revoked is not None
    assert store.revoke(revoked, revoked.id, _NOW) == "revoked"
    waiting_key, waiting_text = _key()
    expired_key, expired_text = _key()
    waiting, _ = store.create_pending("Waiting", None, _NOW, PAIR_APPROVAL_SECONDS, waiting_text)
    expired, _ = store.create_pending(
        "Expired", None, _NOW - timedelta(hours=1), PAIR_APPROVAL_SECONDS, expired_text
    )
    _push(store, waiting, "waiting-token")
    _push(store, expired, "expired-token")
    return _Rows(store, active.id, waiting, expired, revoked.id, waiting_key, expired_key)


def _device_row(store: DeviceTokenStore, device_id: int) -> tuple[str | None, str | None, str]:
    with closing(connect(store.database_path)) as db:
        row = db.execute(
            "SELECT push_token, proof_public_key, name FROM devices WHERE id=?", (device_id,)
        ).fetchone()
    assert row is not None
    return row[0], row[1], row[2]


def _all_rows(store: DeviceTokenStore) -> list[tuple[int, str | None, str | None, str | None]]:
    with closing(connect(store.database_path)) as db:
        return db.execute(
            "SELECT id, push_token, push_environment, proof_public_key FROM devices ORDER BY id"
        ).fetchall()


def test_setters_refuse_waiting_and_expired_rows(tmp_path: Path) -> None:
    rows = _rows(tmp_path)
    store = rows.store
    _push(store, rows.active, _TOKEN)
    before = _all_rows(store)
    for device_id in (rows.waiting, rows.expired, rows.revoked):
        assert not store.set_push_token(device_id, _TOKEN, "production")
        assert not store.set_proof_key(device_id, _key()[1])
    # Nothing moved: the active row keeps the token another id tried to take.
    assert _all_rows(store) == before


def test_storing_a_push_token_clears_it_from_other_live_rows(tmp_path: Path) -> None:
    rows = _rows(tmp_path)
    store = rows.store
    other = store.lookup(store.create_device_token("Other"))
    assert other is not None
    _push(store, rows.waiting, _TOKEN)
    assert store.set_push_token(other.id, _TOKEN, "production")
    assert store.set_push_token(rows.active, _TOKEN, "production")
    assert _device_row(store, rows.active)[0] == _TOKEN
    assert _device_row(store, other.id)[0] is None
    assert _device_row(store, rows.waiting)[0] is None


def _proof(rows: _Rows, device_id: int, private: ec.EllipticCurvePrivateKey) -> None:
    path = rows.store.database_path
    challenge = PolicyStore(path).create_challenge(device_id, datetime.now(UTC))
    canonical = canonical_proof_bytes(
        device_id, "policy:payment", "ask", "allow", "2", "policy", challenge.nonce
    )
    signature = encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256())))
    with closing(connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        verify_and_consume_proof(
            connection,
            DeviceProof(device_id, challenge.challenge_id, signature),
            "policy:payment",
            "ask",
            "allow",
            "2",
            "policy",
        )


def test_proof_refuses_revoked_waiting_and_expired_rows(tmp_path: Path) -> None:
    rows = _rows(tmp_path)
    assert _device_row(rows.store, rows.expired)[1] is not None
    with pytest.raises(DeviceProofError, match=r"^device is still pending$"):
        _proof(rows, rows.waiting, rows.waiting_key)
    with pytest.raises(DeviceProofError, match=r"^device is still pending$"):
        _proof(rows, rows.expired, rows.expired_key)
    with pytest.raises(DeviceProofError, match=r"^device is revoked$"):
        _proof(rows, rows.revoked, _key()[0])


def test_keys_on_waiting_rows_do_not_switch_on_the_key_rule(tmp_path: Path) -> None:
    """A phone holding a pairing code must not make every keyless phone unable to allow."""
    rows = _rows(tmp_path)
    with closing(connect(rows.store.database_path)) as db:
        assert not any_proof_key_registered(db)
    assert rows.store.set_proof_key(rows.active, _key()[1])
    with closing(connect(rows.store.database_path)) as db:
        assert any_proof_key_registered(db)


def test_only_the_active_row_may_decide_an_approval(tmp_path: Path) -> None:
    rows = _rows(tmp_path)
    path = rows.store.database_path
    run = RunStore(path).create_run(ConversationStore(path).create_conversation(None).id)
    approval = ApprovalStore(path).open(
        ApprovalRequest(run.id, "browser_act", "send", "Send", {}, categories=("send",))
    )
    assert approval is not None
    with closing(connect(path)) as db:
        for device_id in (rows.waiting, rows.expired, rows.revoked):
            assert decision_credential(db, approval.id, False, device_id, None) is None
            assert decision_credential(db, approval.id, True, device_id, None) is None
        assert decision_credential(db, approval.id, False, rows.active, None) == "bearer"
        assert decision_credential(db, approval.id, True, rows.active, None) == "bearer"


def test_readers_list_and_watch_only_the_active_row(tmp_path: Path) -> None:
    rows = _rows(tmp_path)
    store = rows.store
    _push(store, rows.active, _TOKEN)
    assert [target.token for target in store.push_targets()] == [_TOKEN]
    assert [device.id for device in store.list_active()] == [rows.active]
    assert store.active(rows.active)
    assert not any(store.active(key) for key in (rows.waiting, rows.expired, rows.revoked))
    assert not store.rename(rows.waiting, "Renamed")
    assert _device_row(store, rows.waiting)[2] == "Waiting"
    sessions = DeviceSessions(store, lambda: _NOW)
    with sessions.watch(rows.waiting) as closed:
        assert closed.is_set()
    with sessions.watch(rows.active) as closed:
        assert not closed.is_set()


def test_no_query_returns_a_revoked_row(tmp_path: Path) -> None:
    store = DeviceTokenStore(tmp_path / "maxd.sqlite3")
    token = store.create_device_token("Phone")
    device = store.lookup(token)
    assert device is not None and device.revoked_at is None
    assert store.revoke(device, device.id, _NOW) == "revoked"
    assert store.lookup(token) is None
    assert store.list_active() == []
    denied, denied_token = store.create_pending("Denied", None, _NOW, PAIR_APPROVAL_SECONDS, None)
    assert store.decide(denied, False, _NOW)
    assert store.lookup(denied_token) is None
    assert store.pending(_NOW) == []
    with sqlite3.connect(store.database_path) as db:
        assert db.execute("SELECT count(*) FROM devices WHERE revoked_at IS NULL").fetchone() == (
            0,
        )
