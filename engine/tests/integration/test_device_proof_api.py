"""Device proof on the policy route: enrollment, challenges, loosening.

A P-256 key is enrolled at pairing, a challenge is fetched per edit, and
the loosening PATCH carries a signature over the exact diff, revision
and purpose from ``docs/device-proof.md`` section 3.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.device_proof import canonical_policy_bytes, decode_base64url, encode_base64url
from maxd.store.local_token import ensure_local_token


def _setup(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    local = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {file.read_text().strip()}"}
    return (
        cast(httpx.Client, TestClient(app)),
        settings,
        local,
    )


def _key_pair() -> tuple[ec.EllipticCurvePrivateKey, str]:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return private, encode_base64url(der)


def _pair(
    client: httpx.Client,
    local_auth: dict[str, str],
    name: str,
    proof_key: str | None,
) -> tuple[int, dict[str, str]]:
    issue = client.post("/v1/pairing", headers=local_auth)
    assert issue.status_code == 200
    body: dict[str, str] = {"code": issue.json()["code"], "device_name": name}
    if proof_key is not None:
        body["proof_public_key"] = proof_key
    exchanged = client.post("/v1/pairing/exchange", json=body)
    assert exchanged.status_code == 200, exchanged.text
    device_id = exchanged.json()["device_id"]
    token = exchanged.json()["token"]
    decision = client.post(
        f"/v1/pairing/pending/{device_id}/decision",
        json={"allow": True},
        headers=local_auth,
    )
    assert decision.status_code == 204
    return device_id, {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}


def _tighten_payment_to_ask(client: httpx.Client, headers: dict[str, str]) -> None:
    patched = client.patch(
        "/v1/policy/categories/payment",
        json={"choice": "ask"},
        headers={**headers, "If-Match": '"1"'},
    )
    assert patched.status_code == 200
    assert patched.json()["revision"] == 2


def _challenge(client: httpx.Client, headers: dict[str, str]) -> tuple[str, str, datetime]:
    created = client.post("/v1/policy/challenges", headers=headers)
    assert created.status_code == 201, created.text
    assert created.headers["cache-control"] == "no-store"
    payload = created.json()
    assert len(decode_base64url(payload["nonce"])) == 32
    expires = datetime.fromisoformat(payload["expires_at"])
    assert expires.tzinfo is not None
    assert 115 <= (expires - datetime.now(UTC)).total_seconds() <= 120
    return payload["challenge_id"], payload["nonce"], expires


def _sign(
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    category: str,
    old: str,
    new: str,
    revision: int,
    nonce: str,
) -> str:
    canonical = canonical_policy_bytes(device_id, category, old, new, revision, nonce)
    return encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256())))


def _patch_with_proof(
    client: httpx.Client,
    headers: dict[str, str],
    category: str,
    new: str,
    revision: int,
    challenge_id: str,
    signature: str,
) -> httpx.Response:
    return client.patch(
        f"/v1/policy/categories/{category}",
        json={
            "choice": new,
            "proof": {"challenge_id": challenge_id, "signature": signature},
        },
        headers={**headers, "If-Match": f'"{revision}"'},
    )


def _revision(client: httpx.Client, headers: dict[str, str]) -> int:
    return int(client.get("/v1/policy", headers=headers).json()["revision"])


def _refused(response: httpx.Response, client: httpx.Client, headers: dict[str, str]) -> None:
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "needs_device_proof"


def test_challenge_then_loosen_succeeds_and_bumps_revision(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        _tighten_payment_to_ask(client, headers)
        challenge_id, nonce, _ = _challenge(client, headers)
        signature = _sign(private, device_id, "payment", "ask", "allow", 2, nonce)
        loosened = _patch_with_proof(
            client, headers, "payment", "allow", 2, challenge_id, signature
        )
        assert loosened.status_code == 200
        assert loosened.headers["etag"] == '"3"'
        assert loosened.json()["revision"] == 3
        row = next(r for r in loosened.json()["categories"] if r["id"] == "payment")
        assert row["choice"] == "allow"
    with sqlite3.connect(settings.database_path) as connection:
        stored_key = connection.execute(
            "SELECT proof_public_key FROM devices WHERE id = ?", (device_id,)
        ).fetchone()
        assert stored_key == (key_text,)
        consumed = connection.execute(
            "SELECT consumed_at FROM policy_challenges WHERE challenge_id = ?",
            (challenge_id,),
        ).fetchone()
        assert consumed is not None and consumed[0] is not None


def test_replay_of_a_consumed_challenge_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        _tighten_payment_to_ask(client, headers)
        challenge_id, nonce, _ = _challenge(client, headers)
        signature = _sign(private, device_id, "payment", "ask", "allow", 2, nonce)
        loosened = _patch_with_proof(
            client, headers, "payment", "allow", 2, challenge_id, signature
        )
        assert loosened.status_code == 200
        # The same challenge for a second loosening, with a fresh valid
        # signature over the new diff, must still fail: it is consumed.
        _, nonce2, _ = _challenge(client, headers)
        assert nonce2 != nonce
        replay_signature = _sign(private, device_id, "delete", "inherit", "allow", 3, nonce)
        _refused(
            _patch_with_proof(
                client, headers, "delete", "allow", 3, challenge_id, replay_signature
            ),
            client,
            headers,
        )
        assert _revision(client, headers) == 3


def test_expired_challenge_is_refused(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        _tighten_payment_to_ask(client, headers)
        challenge_id, nonce, _ = _challenge(client, headers)
        with sqlite3.connect(settings.database_path) as connection, connection:
            connection.execute(
                "UPDATE policy_challenges SET expires_at = ? WHERE challenge_id = ?",
                ((datetime.now(UTC) - timedelta(seconds=1)).timestamp(), challenge_id),
            )
        signature = _sign(private, device_id, "payment", "ask", "allow", 2, nonce)
        _refused(
            _patch_with_proof(client, headers, "payment", "allow", 2, challenge_id, signature),
            client,
            headers,
        )
        assert _revision(client, headers) == 2


def test_another_devices_challenge_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    _, key_a = _key_pair()
    private_b, key_b = _key_pair()
    with client:
        _, headers_a = _pair(client, local_auth, "Phone A", key_a)
        device_b, headers_b = _pair(client, local_auth, "Phone B", key_b)
        _tighten_payment_to_ask(client, headers_a)
        challenge_id, nonce, _ = _challenge(client, headers_a)
        signature = _sign(private_b, device_b, "payment", "ask", "allow", 2, nonce)
        _refused(
            _patch_with_proof(client, headers_b, "payment", "allow", 2, challenge_id, signature),
            client,
            headers_b,
        )
        assert _revision(client, headers_a) == 2


def test_tampered_diff_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        _tighten_payment_to_ask(client, headers)
        challenge_id, nonce, _ = _challenge(client, headers)
        # Signed ask -> allow, sent ask -> inherit.
        signature = _sign(private, device_id, "payment", "ask", "allow", 2, nonce)
        _refused(
            _patch_with_proof(client, headers, "payment", "inherit", 2, challenge_id, signature),
            client,
            headers,
        )
        assert _revision(client, headers) == 2


def test_unenrolled_device_cannot_loosen(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, _ = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Old Phone", None)
        _tighten_payment_to_ask(client, headers)
        challenge_id, nonce, _ = _challenge(client, headers)
        signature = _sign(private, device_id, "payment", "ask", "allow", 2, nonce)
        _refused(
            _patch_with_proof(client, headers, "payment", "allow", 2, challenge_id, signature),
            client,
            headers,
        )
        assert _revision(client, headers) == 2


def test_revoked_device_gets_401_and_loses_its_key(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    _, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        assert client.get("/v1/policy", headers=headers).status_code == 200
        revoked = client.delete(f"/v1/devices/{device_id}", headers=headers)
        assert revoked.status_code == 204
        assert client.get("/v1/policy", headers=headers).status_code == 401
        assert client.post("/v1/policy/challenges", headers=headers).status_code == 401
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT revoked_at, proof_public_key FROM devices WHERE id = ?", (device_id,)
        ).fetchone()
        assert row is not None and row[0] is not None and row[1] is None


def test_bad_key_at_exchange_is_422(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    _, key_text = _key_pair()
    p384 = ec.generate_private_key(ec.SECP384R1())
    der384 = p384.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    bad_keys = [
        "not-a-key!!!",
        key_text + "=",
        encode_base64url(der384),
        encode_base64url(b"hello"),
    ]
    with client:
        for bad in bad_keys:
            issue = client.post("/v1/pairing", headers=local_auth)
            assert issue.status_code == 200
            refused = client.post(
                "/v1/pairing/exchange",
                json={
                    "code": issue.json()["code"],
                    "device_name": "Phone",
                    "proof_public_key": bad,
                },
            )
            assert refused.status_code == 422, bad
        # A valid key still pairs after the refused attempts.
        _pair(client, local_auth, "Phone", key_text)


def test_old_app_exchange_without_a_key_still_pairs(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    with client:
        device_id, headers = _pair(client, local_auth, "Old Phone", None)
        assert client.get("/v1/policy", headers=headers).status_code == 200
        tightened = client.patch(
            "/v1/policy/categories/send",
            json={"choice": "block"},
            headers={**headers, "If-Match": '"1"'},
        )
        assert tightened.status_code == 200
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute(
            "SELECT proof_public_key FROM devices WHERE id = ?", (device_id,)
        ).fetchone() == (None,)


def test_denied_pairing_stores_no_key(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    _, key_text = _key_pair()
    with client:
        issue = client.post("/v1/pairing", headers=local_auth)
        assert issue.status_code == 200
        exchanged = client.post(
            "/v1/pairing/exchange",
            json={
                "code": issue.json()["code"],
                "device_name": "Phone",
                "proof_public_key": key_text,
            },
        )
        assert exchanged.status_code == 200
        device_id = exchanged.json()["device_id"]
        denied = client.post(
            f"/v1/pairing/pending/{device_id}/decision",
            json={"allow": False},
            headers=local_auth,
        )
        assert denied.status_code == 204
        token = exchanged.json()["token"]
        assert (
            client.get(
                "/v1/policy",
                headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"},
            ).status_code
            == 401
        )
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT revoked_at, proof_public_key FROM devices WHERE id = ?", (device_id,)
        ).fetchone()
        assert row is not None and row[0] is not None and row[1] is None


def test_extra_proof_fields_are_422(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        _tighten_payment_to_ask(client, headers)
        challenge_id, nonce, _ = _challenge(client, headers)
        signature = _sign(private, device_id, "payment", "ask", "allow", 2, nonce)
        extra = client.patch(
            "/v1/policy/categories/payment",
            json={
                "choice": "allow",
                "proof": {
                    "challenge_id": challenge_id,
                    "signature": signature,
                    "biometric": True,
                },
            },
            headers={**headers, "If-Match": '"2"'},
        )
        assert extra.status_code == 422
        assert _revision(client, headers) == 2


def _challenge_rows(settings: Settings, device_id: int) -> list[tuple[float, float | None]]:
    with sqlite3.connect(settings.database_path) as connection:
        rows = connection.execute(
            "SELECT expires_at, consumed_at FROM policy_challenges"
            " WHERE device_id = ? ORDER BY rowid",
            (device_id,),
        ).fetchall()
    return [(float(expires), consumed) for expires, consumed in rows]


def test_challenge_loop_cannot_grow_the_table(tmp_path: Path) -> None:
    """Five pending challenges per device; the sixth is 429 and writes nothing."""
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        _tighten_payment_to_ask(client, headers)
        challenges = [_challenge(client, headers) for _ in range(5)]
        sixth = client.post("/v1/policy/challenges", headers=headers)
        assert sixth.status_code == 429, sixth.text
        assert sixth.json()["detail"]["code"] == "too_many_challenges"
        assert len(_challenge_rows(settings, device_id)) == 5
        # The cap is per device: a second device still gets a challenge.
        _, headers_b = _pair(client, local_auth, "Phone B", _key_pair()[1])
        assert client.post("/v1/policy/challenges", headers=headers_b).status_code == 201
        assert len(_challenge_rows(settings, device_id)) == 5
        # Consuming one frees a slot, and the consumed row is pruned on issue.
        first_id, first_nonce, _ = challenges[0]
        signature = _sign(private, device_id, "payment", "ask", "allow", 2, first_nonce)
        loosened = _patch_with_proof(client, headers, "payment", "allow", 2, first_id, signature)
        assert loosened.status_code == 200
        assert client.post("/v1/policy/challenges", headers=headers).status_code == 201
        rows = _challenge_rows(settings, device_id)
        assert len(rows) == 5
        assert all(consumed is None for _, consumed in rows)
        # An expired row is pruned on the next issue instead of counting.
        with sqlite3.connect(settings.database_path) as connection, connection:
            connection.execute(
                "UPDATE policy_challenges SET expires_at = ? WHERE challenge_id = ?",
                (
                    (datetime.now(UTC) - timedelta(seconds=1)).timestamp(),
                    challenges[1][0],
                ),
            )
        assert client.post("/v1/policy/challenges", headers=headers).status_code == 201
        rows = _challenge_rows(settings, device_id)
        assert len(rows) == 5
        assert all(expires > datetime.now(UTC).timestamp() for expires, _ in rows)


def test_stored_non_p256_key_cannot_loosen(tmp_path: Path) -> None:
    """A P-384 key stored past enrollment is refused, valid signature or not."""
    client, settings, local_auth = _setup(tmp_path)
    _, key_text = _key_pair()
    p384 = ec.generate_private_key(ec.SECP384R1())
    der384 = p384.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        _tighten_payment_to_ask(client, headers)
        with sqlite3.connect(settings.database_path) as connection, connection:
            connection.execute(
                "UPDATE devices SET proof_public_key = ? WHERE id = ?",
                (encode_base64url(der384), device_id),
            )
        challenge_id, nonce, _ = _challenge(client, headers)
        canonical = canonical_policy_bytes(device_id, "payment", "ask", "allow", 2, nonce)
        signature = encode_base64url(p384.sign(canonical, ec.ECDSA(hashes.SHA256())))
        _refused(
            _patch_with_proof(client, headers, "payment", "allow", 2, challenge_id, signature),
            client,
            headers,
        )
        assert _revision(client, headers) == 2
