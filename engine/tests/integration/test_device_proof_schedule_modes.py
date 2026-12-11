"""Device proof on the schedule mode route: Ask Risky to Full Auto.

A loosening needs the same proof as a policy loosening
(``docs/device-proof.md`` sections 3 and 4): a fresh challenge,
signed over the exact target, diff, revision ``none`` and purpose.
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
from maxd.schedules.models import (
    ScheduleSpec,
    schedule_create_proof_target,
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

#: The nonce muse (task 166) and this task agreed on for the fixed vectors.
_AGREED_NONCE = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"


def _setup(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str]]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    local = {"X-Max-API": "3", "Authorization": f"Bearer {file.read_text().strip()}"}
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
    return device_id, {"X-Max-API": "3", "Authorization": f"Bearer {token}"}


def _device_seven(
    client: httpx.Client, local_auth: dict[str, str], key_text: str
) -> tuple[int, dict[str, str]]:
    """Pair five spare devices so the keyed one lands on id 7."""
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


def _schedule(client: httpx.Client, headers: dict[str, str]) -> str:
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


def _schedule_mode(client: httpx.Client, headers: dict[str, str], schedule_id: str) -> str:
    fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
    assert fetched.status_code == 200, fetched.text
    return str(fetched.json()["approval_mode"])


def _consumed(settings: Settings, challenge_id: str) -> bool:
    with sqlite3.connect(settings.database_path) as connection:
        row = connection.execute(
            "SELECT consumed_at FROM policy_challenges WHERE challenge_id = ?",
            (challenge_id,),
        ).fetchone()
    return row is not None and row[0] is not None


def test_schedule_challenge_then_loosen_succeeds_and_consumes(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        schedule_id = _schedule(client, headers)
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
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
        assert loosened.json()["approval_mode"] == "full_auto"
    assert _consumed(settings, challenge_id)


def test_schedule_replay_of_a_consumed_challenge_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        first = _schedule(client, headers)
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
            private,
            device_id,
            f"schedule:{first}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        loosened = client.patch(
            f"/v1/schedules/{first}",
            json={
                "approval_mode": "full_auto",
                "proof": {"challenge_id": challenge_id, "signature": signature},
            },
            headers=headers,
        )
        assert loosened.status_code == 200, loosened.text
        # The same challenge for a second schedule, with a fresh valid
        # signature over that schedule's diff, must still fail: consumed.
        second = _schedule(client, headers)
        replay = _sign(
            private,
            device_id,
            f"schedule:{second}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        _refused(
            client.patch(
                f"/v1/schedules/{second}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": replay},
                },
                headers=headers,
            )
        )
        assert _schedule_mode(client, headers, second) == "ask_risky"


def test_schedule_wrong_target_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        first = _schedule(client, headers)
        second = _schedule(client, headers)
        challenge_id, nonce = _challenge(client, headers)
        wrong_target = _sign(
            private,
            device_id,
            f"schedule:{first}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        _refused(
            client.patch(
                f"/v1/schedules/{second}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": wrong_target},
                },
                headers=headers,
            )
        )
        assert _schedule_mode(client, headers, second) == "ask_risky"


def test_schedule_proof_free_changes_still_work(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        goal = client.post("/v1/goals", json={"title": "Goal", "category": "work"}, headers=headers)
        assert goal.status_code == 201
        run_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        # Born Full Auto needs proof (task 215); tightening and pausing
        # after that stay proof-free, which is what this test pins.
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
            private,
            device_id,
            schedule_create_proof_target("Plan", None, "Europe/Helsinki", "full_auto"),
            "none",
            "full_auto",
            "schedule_create",
            nonce,
        )
        created = client.post(
            "/v1/schedules",
            json={
                "goal_id": goal.json()["id"],
                "prompt": "Plan",
                "kind": "once",
                "run_at": run_at,
                "timezone": "Europe/Helsinki",
                "approval_mode": "full_auto",
                "proof": {"challenge_id": challenge_id, "signature": signature},
            },
            headers=headers,
        )
        assert created.status_code == 201, created.text
        schedule_id = created.json()["id"]
        tightened = client.patch(
            f"/v1/schedules/{schedule_id}", json={"approval_mode": "ask_risky"}, headers=headers
        )
        assert tightened.status_code == 200
        paused = client.patch(
            f"/v1/schedules/{schedule_id}", json={"enabled": False}, headers=headers
        )
        assert paused.status_code == 200
        assert paused.json()["enabled"] is False
        _refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={"approval_mode": "full_auto"},
                headers=headers,
            )
        )
        assert _schedule_mode(client, headers, schedule_id) == "ask_risky"


def test_schedule_loosening_with_another_change_is_422(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        schedule_id = _schedule(client, headers)
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
            private,
            device_id,
            f"schedule:{schedule_id}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        refused = client.patch(
            f"/v1/schedules/{schedule_id}",
            json={
                "approval_mode": "full_auto",
                "enabled": False,
                "proof": {"challenge_id": challenge_id, "signature": signature},
            },
            headers=headers,
        )
        assert refused.status_code == 422, refused.text
    assert _schedule_mode(client, headers, schedule_id) == "ask_risky"
    assert not _consumed(settings, challenge_id)


def test_schedule_unenrolled_device_cannot_loosen(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, _ = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Old Phone", None)
        schedule_id = _schedule(client, headers)
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
            private,
            device_id,
            f"schedule:{schedule_id}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        _refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": signature},
                },
                headers=headers,
            )
        )
        assert _schedule_mode(client, headers, schedule_id) == "ask_risky"


def test_schedule_agreed_canonical_vector(tmp_path: Path) -> None:
    """The exact bytes muse (task 166) signs, device 7, schedule 9.

    The byte form itself is pinned in tests/unit/test_device_proof.py;
    this test proves the engine accepts those bytes end to end.
    """
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _device_seven(client, local_auth, key_text)
        assert device_id == 7
        goal = client.post("/v1/goals", json={"title": "Goal", "category": "work"}, headers=headers)
        assert goal.status_code == 201
        run_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        with sqlite3.connect(settings.database_path) as connection, connection:
            connection.execute(
                "INSERT INTO schedules (id, goal_id, prompt, kind, run_at, timezone,"
                " needs_desktop, approval_mode, provider, enabled, created_at)"
                " VALUES ('9', ?, 'Do', 'once', ?, 'Etc/UTC', 0, 'ask_risky',"
                " 'claude-subscription', 1, ?)",
                (goal.json()["id"], run_at, datetime.now(UTC).isoformat()),
            )
            connection.execute(
                "INSERT INTO policy_challenges (challenge_id, device_id, nonce, expires_at)"
                " VALUES ('agreed-schedule', 7, ?, ?)",
                (
                    _AGREED_NONCE,
                    (datetime.now(UTC) + timedelta(seconds=120)).timestamp(),
                ),
            )
        signature = _sign(
            private, 7, "schedule:9", "ask_risky", "full_auto", "schedule_mode", _AGREED_NONCE
        )
        loosened = client.patch(
            "/v1/schedules/9",
            json={
                "approval_mode": "full_auto",
                "proof": {"challenge_id": "agreed-schedule", "signature": signature},
            },
            headers=headers,
        )
        assert loosened.status_code == 200, loosened.text
        assert loosened.json()["approval_mode"] == "full_auto"


def _create_full_auto(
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


def test_create_full_auto_without_proof_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    _, key_text = _key_pair()
    with client:
        _, headers = _pair(client, local_auth, "Phone", key_text)
        _refused(_create_full_auto(client, headers, None))
        listed = client.get("/v1/schedules", headers=headers)
        assert listed.status_code == 200 and listed.json() == []


def test_create_full_auto_with_proof_succeeds_and_consumes(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
            private,
            device_id,
            schedule_create_proof_target("Plan", None, "Europe/Helsinki", "full_auto"),
            "none",
            "full_auto",
            "schedule_create",
            nonce,
        )
        created = _create_full_auto(
            client, headers, {"challenge_id": challenge_id, "signature": signature}
        )
        assert created.status_code == 201, created.text
        assert created.json()["approval_mode"] == "full_auto"
        assert "proof" not in created.json()
    assert _consumed(settings, challenge_id)


def test_create_full_auto_from_a_device_without_a_key_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    with client:
        _, headers = _pair(client, local_auth, "Phone", None)
        _refused(_create_full_auto(client, headers, None))
        # Ask Risky creation still needs no proof, key or not.
        run_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        created = client.post(
            "/v1/schedules",
            json={"prompt": "Plan", "kind": "once", "run_at": run_at},
            headers=headers,
        )
        assert created.status_code == 201, created.text
        assert created.json()["approval_mode"] == "ask_risky"


def test_create_full_auto_signature_binds_the_spec(tmp_path: Path) -> None:
    """A signature for one schedule cannot create a different one.

    The target hashes the canonical spec (task 215), so reusing the
    captured proof with another prompt is refused, writes nothing and
    does not consume the challenge: the schedule it was signed for
    still creates with the same proof.
    """
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        challenge_id, nonce = _challenge(client, headers)
        signature = _sign(
            private,
            device_id,
            schedule_create_proof_target("Plan", None, "Europe/Helsinki", "full_auto"),
            "none",
            "full_auto",
            "schedule_create",
            nonce,
        )
        proof = {"challenge_id": challenge_id, "signature": signature}
        _refused(_create_full_auto(client, headers, proof, prompt="Other"))
        listed = client.get("/v1/schedules", headers=headers)
        assert listed.status_code == 200 and listed.json() == []
        assert not _consumed(settings, challenge_id)
        created = _create_full_auto(client, headers, proof)
        assert created.status_code == 201, created.text
    assert _consumed(settings, challenge_id)


def _full_auto_schedule(
    client: httpx.Client,
    headers: dict[str, str],
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
) -> tuple[str, datetime, str]:
    """A one-off schedule loosened to Full Auto, ready to edit."""
    schedule_id = _schedule(client, headers)
    fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
    run_at = datetime.fromisoformat(fetched.json()["run_at"])
    timezone = fetched.json()["timezone"]
    challenge_id, nonce = _challenge(client, headers)
    signature = _sign(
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


def _edit_proof(
    client: httpx.Client,
    headers: dict[str, str],
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    schedule_id: str,
    spec: ScheduleSpec,
    old: str = "full_auto",
) -> dict[str, str]:
    challenge_id, nonce = _challenge(client, headers)
    signature = _sign(
        private,
        device_id,
        schedule_edit_proof_target(schedule_id, spec),
        old,
        "full_auto",
        "schedule_edit",
        nonce,
    )
    return {"challenge_id": challenge_id, "signature": signature}


def _once_spec(prompt: str, run_at: datetime, timezone: str) -> ScheduleSpec:
    return ScheduleSpec(
        prompt=prompt,
        kind="once",
        run_at=run_at,
        timezone=timezone,
        approval_mode="full_auto",
    )


def test_editing_a_full_auto_schedule_without_proof_is_refused(tmp_path: Path) -> None:
    """Task 278: the create proof is meaningless if a bearer can edit."""
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        schedule_id, run_at, timezone = _full_auto_schedule(client, headers, private, device_id)
        # The stored zone is the host's own, so pick one that differs from it.
        other_zone = "Asia/Tokyo" if timezone != "Asia/Tokyo" else "America/New_York"
        for patch in (
            {"prompt": "Other"},
            {"run_at": (run_at + timedelta(days=1)).isoformat()},
            {"timezone": other_zone},
            {"prompt": "Other", "enabled": False},
        ):
            _refused(client.patch(f"/v1/schedules/{schedule_id}", json=patch, headers=headers))
        fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
        assert fetched.json()["prompt"] == "Plan"
        assert fetched.json()["enabled"] is True
        # A patch that changes no content still needs no proof.
        same = client.patch(
            f"/v1/schedules/{schedule_id}", json={"prompt": "Plan"}, headers=headers
        )
        assert same.status_code == 200, same.text


def test_editing_a_full_auto_schedule_with_proof_succeeds_and_replay_fails(
    tmp_path: Path,
) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        schedule_id, run_at, timezone = _full_auto_schedule(client, headers, private, device_id)
        proof = _edit_proof(
            client, headers, private, device_id, schedule_id, _once_spec("Other", run_at, timezone)
        )
        edited = client.patch(
            f"/v1/schedules/{schedule_id}",
            json={"prompt": "Other", "proof": proof},
            headers=headers,
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["prompt"] == "Other"
        assert edited.json()["approval_mode"] == "full_auto"
        assert _consumed(settings, proof["challenge_id"])
        _refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={"prompt": "Again", "proof": proof},
                headers=headers,
            )
        )
        fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
        assert fetched.json()["prompt"] == "Other"


def test_edit_proof_for_another_spec_is_refused_and_not_consumed(tmp_path: Path) -> None:
    client, settings, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        schedule_id, run_at, timezone = _full_auto_schedule(client, headers, private, device_id)
        moved = run_at + timedelta(days=1)
        proof = _edit_proof(
            client, headers, private, device_id, schedule_id, _once_spec("Plan", moved, timezone)
        )
        # Signed for the moved time, sent with another prompt: refused.
        _refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={"prompt": "Other", "run_at": moved.isoformat(), "proof": proof},
                headers=headers,
            )
        )
        assert not _consumed(settings, proof["challenge_id"])
        edited = client.patch(
            f"/v1/schedules/{schedule_id}",
            json={"run_at": moved.isoformat(), "proof": proof},
            headers=headers,
        )
        assert edited.status_code == 200, edited.text
        assert datetime.fromisoformat(edited.json()["run_at"]) == moved


def test_disable_downgrade_and_ask_risky_edits_need_no_proof(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        schedule_id, _, _ = _full_auto_schedule(client, headers, private, device_id)
        disabled = client.patch(
            f"/v1/schedules/{schedule_id}", json={"enabled": False}, headers=headers
        )
        assert disabled.status_code == 200, disabled.text
        # Lowering to Ask Risky may carry the content edit with it; the
        # mode is never silently downgraded behind a Full Auto label.
        lowered = client.patch(
            f"/v1/schedules/{schedule_id}",
            json={"approval_mode": "ask_risky", "prompt": "Other"},
            headers=headers,
        )
        assert lowered.status_code == 200, lowered.text
        assert lowered.json()["approval_mode"] == "ask_risky"
        assert lowered.json()["prompt"] == "Other"
        edited = client.patch(
            f"/v1/schedules/{schedule_id}", json={"prompt": "Again"}, headers=headers
        )
        assert edited.status_code == 200, edited.text


def test_loosening_with_a_content_edit_signs_the_new_spec(tmp_path: Path) -> None:
    client, _, local_auth = _setup(tmp_path)
    private, key_text = _key_pair()
    with client:
        device_id, headers = _pair(client, local_auth, "Phone", key_text)
        schedule_id = _schedule(client, headers)
        fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
        run_at = datetime.fromisoformat(fetched.json()["run_at"])
        timezone = fetched.json()["timezone"]
        # The bare mode proof does not cover a content edit.
        challenge_id, nonce = _challenge(client, headers)
        mode_signature = _sign(
            private,
            device_id,
            f"schedule:{schedule_id}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        _refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={
                    "approval_mode": "full_auto",
                    "prompt": "Other",
                    "proof": {"challenge_id": challenge_id, "signature": mode_signature},
                },
                headers=headers,
            )
        )
        proof = _edit_proof(
            client,
            headers,
            private,
            device_id,
            schedule_id,
            _once_spec("Other", run_at, timezone),
            old="ask_risky",
        )
        loosened = client.patch(
            f"/v1/schedules/{schedule_id}",
            json={"approval_mode": "full_auto", "prompt": "Other", "proof": proof},
            headers=headers,
        )
        assert loosened.status_code == 200, loosened.text
        assert loosened.json()["approval_mode"] == "full_auto"
        assert loosened.json()["prompt"] == "Other"
