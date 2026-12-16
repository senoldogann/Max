"""Shared helpers for the schedule device-proof tests.

An authenticated app on an isolated data dir, paired devices with or
without a proof key, fresh challenges and signatures made the way the
apps make them (``docs/device-proof.md`` sections 3 and 4), and the
schedules the tests loosen, create at Full Auto or edit.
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
from maxd.schedules.models import (
    ScheduleSpec,
    schedule_edit_proof_target,
)
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.device_proof import (
    canonical_proof_bytes,
    decode_base64url,
    encode_base64url,
)
from maxd.store.local_token import ensure_local_token


def proof_app(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    local = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {file.read_text().strip()}"}
    return cast(httpx.Client, TestClient(app)), settings, local


def key_pair() -> tuple[ec.EllipticCurvePrivateKey, str]:
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(Encoding.DER, PublicFormat.SubjectPublicKeyInfo)
    return private, encode_base64url(der)


def pair_device(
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


def device_seven(
    client: httpx.Client, local_auth: dict[str, str], key_text: str
) -> tuple[int, dict[str, str]]:
    """Pair five spare devices so the keyed one lands on id 7."""
    for index in range(5):
        pair_device(client, local_auth, f"Spare {index}", None)
    return pair_device(client, local_auth, "Phone", key_text)


def new_challenge(client: httpx.Client, headers: dict[str, str]) -> tuple[str, str]:
    created = client.post("/v1/policy/challenges", headers=headers)
    assert created.status_code == 201, created.text
    payload = created.json()
    assert len(decode_base64url(payload["nonce"])) == 32
    return payload["challenge_id"], payload["nonce"]


def sign(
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


def assert_refused(response: httpx.Response) -> None:
    assert response.status_code == 403, response.text
    assert response.json()["detail"]["code"] == "needs_device_proof"


def ask_risky_schedule(client: httpx.Client, headers: dict[str, str]) -> str:
    """A schedule at Ask Risky, ready to loosen."""
    goal = client.post("/v1/goals", json={"title": "Goal", "category": "work"}, headers=headers)
    assert goal.status_code == 201, goal.text
    run_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    created = client.post(
        "/v1/schedules",
        json={"goal_id": goal.json()["id"], "prompt": "Plan", "kind": "once", "run_at": run_at},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    assert created.json()["approval_mode"] == "ask_risky"
    return created.json()["id"]


def schedule_mode(client: httpx.Client, headers: dict[str, str], schedule_id: str) -> str:
    fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    return str(fetched.json()["approval_mode"])


def consumed(settings: Settings, challenge_id: str) -> bool:
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT consumed_at FROM policy_challenges WHERE challenge_id = ?",
            (challenge_id,),
        ).fetchone()
    return row is not None and row[0] is not None


def create_full_auto(
    client: httpx.Client,
    headers: dict[str, str],
    proof: dict[str, str] | None,
    prompt: str = "Plan",
) -> httpx.Response:
    run_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    body: dict[str, object] = {
        "prompt": prompt,
        "kind": "once",
        "run_at": run_at,
        "timezone": "Europe/Helsinki",
        "approval_mode": "full_auto",
    }
    if proof is not None:
        body["proof"] = proof
    return client.post("/v1/schedules", json=body, headers=headers)


def full_auto_schedule(
    client: httpx.Client,
    headers: dict[str, str],
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
) -> tuple[str, datetime, str]:
    """A one-off schedule loosened to Full Auto, ready to edit."""
    schedule_id = ask_risky_schedule(client, headers)
    fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
    run_at = datetime.fromisoformat(fetched.json()["run_at"])
    timezone = fetched.json()["timezone"]
    challenge_id, nonce = new_challenge(client, headers)
    signature = sign(
        private,
        device_id,
        f"schedule:{schedule_id}",
        "ask_risky",
        "full_auto",
        "schedule_mode",
        nonce,
    )
    loosened = client.patch(
        f"/v1/schedules/{schedule_id}",
        json={
            "approval_mode": "full_auto",
            "proof": {"challenge_id": challenge_id, "signature": signature},
        },
        headers=headers,
    )
    assert loosened.status_code == 200, loosened.text
    return schedule_id, run_at, timezone


def edit_proof(
    client: httpx.Client,
    headers: dict[str, str],
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    schedule_id: str,
    spec: ScheduleSpec,
    old: str = "full_auto",
) -> dict[str, str]:
    challenge_id, nonce = new_challenge(client, headers)
    signature = sign(
        private,
        device_id,
        schedule_edit_proof_target(schedule_id, spec),
        old,
        "full_auto",
        "schedule_edit",
        nonce,
    )
    return {"challenge_id": challenge_id, "signature": signature}


def once_spec(prompt: str, run_at: datetime, timezone: str) -> ScheduleSpec:
    return ScheduleSpec(
        prompt=prompt,
        kind="once",
        run_at=run_at,
        timezone=timezone,
        approval_mode="full_auto",
    )
