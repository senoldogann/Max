"""Mac local-owner enrollment of the device proof key.

PUT /v1/devices/self/proof-key (``docs/device-proof.md`` section 2)
writes the key only to the calling local device's row; a paired
device is refused, and the enrolled key then loosens chats.
"""

import sqlite3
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
from maxd.store.device_proof import (
    canonical_proof_bytes,
    decode_base64url,
    encode_base64url,
)
from maxd.store.local_token import ensure_local_token

#: The nonce muse (task 166) and this task agreed on for the fixed vectors.
_AGREED_NONCE = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"


def _setup(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    local = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {file.read_text().strip()}"}
    return cast(httpx.Client, TestClient(app)), settings, local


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


def _challenge(client: httpx.Client, headers: dict[str, str]) -> tuple[str, str]:
    created = client.post("/v1/policy/challenges", headers=headers)
    assert created.status_code == 201, created.text
    payload = created.json()
    assert len(decode_base64url(payload["nonce"])) == 32
    return payload["challenge_id"], payload["nonce"]


def _sign(
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    target: str,
    old: str,
    new: str,
    purpose: str,
    nonce: str,
) -> str:
    canonical = canonical_proof_bytes(device_id, target, old, new, "none", purpose, nonce)
    return encode_base64url(private.sign(canonical, ec.ECDSA(hashes.SHA256())))


def _refused(response: httpx.Response) -> None:
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "needs_device_proof"


def _chat(client: httpx.Client, headers: dict[str, str]) -> str:
    """A chat tightened to Ask Risky, ready to loosen."""
    created = client.post("/v1/conversations", json={}, headers=headers)
    assert created.status_code == 201, created.text
    conversation_id = created.json()["id"]
    tightened = client.patch(
        f"/v1/conversations/{conversation_id}",
        json={"approval_mode": "ask_risky"},
        headers=headers,
    )
    assert tightened.status_code == 200, tightened.text
    return conversation_id


def _chat_mode(settings: Settings, conversation_id: str) -> str:
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT approval_mode FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone()
    assert row is not None
    return str(row[0])


def _stored_key(settings: Settings, device_id: int) -> str | None:
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT proof_public_key FROM devices WHERE id = ?", (device_id,)
        ).fetchone()
    return str(row[0]) if row is not None and row[0] is not None else None


def _local_id(settings: Settings) -> int:
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute("SELECT id FROM devices WHERE kind = 'local'").fetchone()
    assert row is not None
    return int(row[0])


def _loosen_chat(
    client: httpx.Client,
    headers: dict[str, str],
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    conversation_id: str,
) -> httpx.Response:
    challenge_id, nonce = _challenge(client, headers)
    signature = _sign(
        private,
        device_id,
        f"conversation:{conversation_id}",
        "ask_risky",
        "full_auto",
        "conversation_mode",
        nonce,
    )
    return client.patch(
        f"/v1/conversations/{conversation_id}",
        json={
            "approval_mode": "full_auto",
            "proof": {"challenge_id": challenge_id, "signature": signature},
        },
        headers=headers,
    )


def test_local_enrollment_enables_loosening(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        enrolled = client.put(
            "/v1/devices/self/proof-key",
            json={"proof_public_key": key_text},
            headers=local_auth,
        )
        assert enrolled.status_code == 200, enrolled.text
        assert enrolled.json() == {"ok": True}
        local_id = _local_id(settings)
        assert _stored_key(settings, local_id) == key_text
        conversation_id = _chat(client, local_auth)
        assert (
            _loosen_chat(client, local_auth, private, local_id, conversation_id).status_code == 200
        )
    assert _chat_mode(settings, conversation_id) == "full_auto"


def test_remote_device_cannot_enroll(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    _, local_key = _key_pair()
    _, phone_key = _key_pair()
    with client:
        enrolled = client.put(
            "/v1/devices/self/proof-key",
            json={"proof_public_key": local_key},
            headers=local_auth,
        )
        assert enrolled.status_code == 200
        _, phone_headers = _pair(client, local_auth, "Phone", phone_key)
        refused = client.put(
            "/v1/devices/self/proof-key",
            json={"proof_public_key": phone_key},
            headers=phone_headers,
        )
        assert refused.status_code == 403, refused.text
    assert _stored_key(settings, _local_id(settings)) == local_key


def test_bad_enrollment_key_is_422(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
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
            refused = client.put(
                "/v1/devices/self/proof-key",
                json={"proof_public_key": bad},
                headers=local_auth,
            )
            assert refused.status_code == 422, bad
        extra = client.put(
            "/v1/devices/self/proof-key",
            json={"proof_public_key": key_text, "biometric": True},
            headers=local_auth,
        )
        assert extra.status_code == 422
    assert _stored_key(settings, _local_id(settings)) is None


def test_re_enrollment_replaces_the_key(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private_old, key_old = _key_pair()
    private_new, key_new = _key_pair()
    with client:
        assert (
            client.put(
                "/v1/devices/self/proof-key",
                json={"proof_public_key": key_old},
                headers=local_auth,
            ).status_code
            == 200
        )
        local_id = _local_id(settings)
        first = _chat(client, local_auth)
        assert _loosen_chat(client, local_auth, private_old, local_id, first).status_code == 200
        assert (
            client.put(
                "/v1/devices/self/proof-key",
                json={"proof_public_key": key_new},
                headers=local_auth,
            ).status_code
            == 200
        )
        second = _chat(client, local_auth)
        # The old key no longer signs a loosening.
        _refused(_loosen_chat(client, local_auth, private_old, local_id, second))
        assert _chat_mode(settings, second) == "ask_risky"
        assert _loosen_chat(client, local_auth, private_new, local_id, second).status_code == 200
    assert _stored_key(settings, local_id) == key_new
