"""Device proof on the chat mode route: Ask Risky to Full Auto.

A loosening needs the same proof as a policy loosening
(``docs/device-proof.md`` sections 3 and 4).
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


def _device_seven(
    client: httpx.Client, local_auth: dict[str, str], key_text: str
) -> tuple[int, dict[str, str]]:
    for index in range(5):
        _pair(client, local_auth, f"Spare {index}", None)
    return _pair(client, local_auth, "Phone", key_text)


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


def _consumed(settings: Settings, challenge_id: str) -> bool:
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT consumed_at FROM policy_challenges WHERE challenge_id = ?",
            (challenge_id,),
        ).fetchone()
    return row is not None and row[0] is not None


def test_chat_challenge_then_loosen_succeeds_and_consumes(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        conversation_id = _chat(client, headers)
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
        loosened = client.patch(
            f"/v1/conversations/{conversation_id}",
            json={
                "approval_mode": "full_auto",
                "proof": {"challenge_id": challenge_id, "signature": signature},
            },
            headers=headers,
        )
        assert loosened.status_code == 200, loosened.text
        assert loosened.json()["approval_mode"] == "full_auto"
    assert _consumed(settings, challenge_id)


def test_chat_replay_of_a_consumed_challenge_is_refused(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        first = _chat(client, headers)
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
            private,
            device_id,
            f"conversation:{first}",
            "ask_risky",
            "full_auto",
            "conversation_mode",
            nonce,
        )
        loosened = client.patch(
            f"/v1/conversations/{first}",
            json={
                "approval_mode": "full_auto",
                "proof": {"challenge_id": challenge_id, "signature": signature},
            },
            headers=headers,
        )
        assert loosened.status_code == 200, loosened.text
        # The same challenge must still fail on a second chat: consumed.
        second = _chat(client, headers)
        replay = _sign(
            private,
            device_id,
            f"conversation:{second}",
            "ask_risky",
            "full_auto",
            "conversation_mode",
            nonce,
        )
        _refused(
            client.patch(
                f"/v1/conversations/{second}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": replay},
                },
                headers=headers,
            )
        )
        assert _chat_mode(settings, second) == "ask_risky"


def test_chat_wrong_target_and_purpose_are_refused(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        first = _chat(client, headers)
        second = _chat(client, headers)
        challenge_id, nonce = _challenge(client, headers)
        # Signed for the first chat, sent to the second.
        wrong_target = _sign(
            private,
            device_id,
            f"conversation:{first}",
            "ask_risky",
            "full_auto",
            "conversation_mode",
            nonce,
        )
        _refused(
            client.patch(
                f"/v1/conversations/{second}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": wrong_target},
                },
                headers=headers,
            )
        )
        # Signed with the policy purpose, sent to the chat route.
        wrong_purpose = _sign(
            private,
            device_id,
            f"conversation:{first}",
            "ask_risky",
            "full_auto",
            "policy",
            nonce,
        )
        _refused(
            client.patch(
                f"/v1/conversations/{first}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": wrong_purpose},
                },
                headers=headers,
            )
        )
        assert _chat_mode(settings, first) == "ask_risky"
        assert _chat_mode(settings, second) == "ask_risky"


def test_chat_proof_free_changes_still_work(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    _, key_text = _key_pair()
    with client:
        _, headers = _pair(client, local_auth, "Phone", key_text)
        conversation_id = _chat(client, headers)
        same = client.patch(
            f"/v1/conversations/{conversation_id}",
            json={"approval_mode": "ask_risky"},
            headers=headers,
        )
        assert same.status_code == 200
        renamed = client.patch(
            f"/v1/conversations/{conversation_id}",
            json={"title": "Plans"},
            headers=headers,
        )
        assert renamed.status_code == 200
        assert renamed.json()["title"] == "Plans"
        _refused(
            client.patch(
                f"/v1/conversations/{conversation_id}",
                json={"approval_mode": "full_auto"},
                headers=headers,
            )
        )
        created = client.post("/v1/conversations", json={}, headers=headers)
        assert created.status_code == 201
        assert created.json()["approval_mode"] == "full_auto"
    assert _chat_mode(settings, conversation_id) == "ask_risky"


def test_chat_loosening_with_another_change_is_422(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        conversation_id = _chat(client, headers)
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
        refused = client.patch(
            f"/v1/conversations/{conversation_id}",
            json={
                "title": "Plans",
                "approval_mode": "full_auto",
                "proof": {"challenge_id": challenge_id, "signature": signature},
            },
            headers=headers,
        )
        assert refused.status_code == 422, refused.text
    assert _chat_mode(settings, conversation_id) == "ask_risky"
    assert not _consumed(settings, challenge_id)


def test_chat_unenrolled_device_cannot_loosen(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, _ = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Old Phone", None)
        conversation_id = _chat(client, headers)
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
        _refused(
            client.patch(
                f"/v1/conversations/{conversation_id}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": signature},
                },
                headers=headers,
            )
        )
    assert _chat_mode(settings, conversation_id) == "ask_risky"


def test_chat_agreed_canonical_vector(tmp_path: Path) -> None:
    """The exact bytes muse (task 166) signs: device 7, conversation 42.

    The byte form is pinned in tests/unit/test_device_proof.py.
    """
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _device_seven(client, local_auth, key_text)
        assert device_id == 7
        with sqlite3.connect(settings.database_path) as connection, connection:
            connection.execute(
                "INSERT INTO conversations (id, title, created_at, title_kind, approval_mode)"
                " VALUES ('42', 'Agreed', ?, 'literal', 'ask_risky')",
                (datetime.now(UTC).isoformat(),),
            )
            connection.execute(
                "INSERT INTO policy_challenges (challenge_id, device_id, nonce, expires_at)"
                " VALUES ('agreed-chat', 7, ?, ?)",
                (
                    _AGREED_NONCE,
                    (datetime.now(UTC) + timedelta(seconds=120)).timestamp(),
                ),
            )
        signature = _sign(
            private,
            7,
            "conversation:42",
            "ask_risky",
            "full_auto",
            "conversation_mode",
            _AGREED_NONCE,
        )
        loosened = client.patch(
            "/v1/conversations/42",
            json={
                "approval_mode": "full_auto",
                "proof": {"challenge_id": "agreed-chat", "signature": signature},
            },
            headers=headers,
        )
        assert loosened.status_code == 200, loosened.text
        assert loosened.json()["approval_mode"] == "full_auto"
