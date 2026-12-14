"""Device proof on schedule creation: born at Full Auto.

Creating a schedule at Full Auto needs a proof signed over the
canonical spec (task 215); Ask Risky creation needs none.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.schedules.models import schedule_create_proof_target
from support.schedule_proof import (
    assert_refused,
    consumed,
    create_full_auto,
    key_pair,
    new_challenge,
    pair_device,
    proof_app,
    sign,
)


def test_create_full_auto_without_proof_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    client, _, local_auth = proof_app(tmp_path)
    _, key_text = key_pair()
    with client:
        _, headers = pair_device(client, local_auth, "Phone", key_text)
        assert_refused(create_full_auto(client, headers, None))
        listed = client.get("/v1/schedules", headers=headers)
        assert listed.status_code == 200 and listed.json() == []


def test_create_full_auto_with_proof_succeeds_and_consumes(tmp_path: Path) -> None:
    client, settings, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        challenge_id, nonce = new_challenge(client, headers)
        signature = sign(
            private,
            device_id,
            schedule_create_proof_target("Plan", None, "Europe/Helsinki", "full_auto"),
            "none",
            "full_auto",
            "schedule_create",
            nonce,
        )
        created = create_full_auto(
            client, headers, {"challenge_id": challenge_id, "signature": signature}
        )
        assert created.status_code == 201, created.text
        assert created.json()["approval_mode"] == "full_auto"
        assert "proof" not in created.json()
    assert consumed(settings, challenge_id)


def test_create_full_auto_from_a_device_without_a_key_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = proof_app(tmp_path)
    with client:
        _, headers = pair_device(client, local_auth, "Phone", None)
        assert_refused(create_full_auto(client, headers, None))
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
    client, settings, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        challenge_id, nonce = new_challenge(client, headers)
        signature = sign(
            private,
            device_id,
            schedule_create_proof_target("Plan", None, "Europe/Helsinki", "full_auto"),
            "none",
            "full_auto",
            "schedule_create",
            nonce,
        )
        proof = {"challenge_id": challenge_id, "signature": signature}
        assert_refused(create_full_auto(client, headers, proof, prompt="Other"))
        listed = client.get("/v1/schedules", headers=headers)
        assert listed.status_code == 200 and listed.json() == []
        assert not consumed(settings, challenge_id)
        created = create_full_auto(client, headers, proof)
        assert created.status_code == 201, created.text
    assert consumed(settings, challenge_id)
