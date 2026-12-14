"""Device proof on content edits of a Full Auto schedule.

Changing what a Full Auto schedule does needs a proof signed over the
new spec (task 278); disabling, lowering and Ask Risky edits do not.
"""

from datetime import datetime, timedelta
from pathlib import Path

from support.schedule_proof import (
    ask_risky_schedule,
    assert_refused,
    consumed,
    edit_proof,
    full_auto_schedule,
    key_pair,
    new_challenge,
    once_spec,
    pair_device,
    proof_app,
    sign,
)


def test_editing_a_full_auto_schedule_without_proof_is_refused(tmp_path: Path) -> None:
    """Task 278: the create proof is meaningless if a bearer can edit."""
    client, _, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        schedule_id, run_at, timezone = full_auto_schedule(client, headers, private, device_id)
        # The stored zone is the host's own, so pick one that differs from it.
        other_zone = "Asia/Tokyo" if timezone != "Asia/Tokyo" else "America/New_York"
        for patch in (
            {"prompt": "Other"},
            {"run_at": (run_at + timedelta(days=1)).isoformat()},
            {"timezone": other_zone},
            {"prompt": "Other", "enabled": False},
        ):
            assert_refused(
                client.patch(f"/v1/schedules/{schedule_id}", json=patch, headers=headers)
            )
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
    client, settings, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        schedule_id, run_at, timezone = full_auto_schedule(client, headers, private, device_id)
        proof = edit_proof(
            client, headers, private, device_id, schedule_id, once_spec("Other", run_at, timezone)
        )
        edited = client.patch(
            f"/v1/schedules/{schedule_id}",
            json={"prompt": "Other", "proof": proof},
            headers=headers,
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["prompt"] == "Other"
        assert edited.json()["approval_mode"] == "full_auto"
        assert consumed(settings, proof["challenge_id"])
        assert_refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={"prompt": "Again", "proof": proof},
                headers=headers,
            )
        )
        fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
        assert fetched.json()["prompt"] == "Other"


def test_edit_proof_for_another_spec_is_refused_and_not_consumed(tmp_path: Path) -> None:
    client, settings, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        schedule_id, run_at, timezone = full_auto_schedule(client, headers, private, device_id)
        moved = run_at + timedelta(days=1)
        proof = edit_proof(
            client, headers, private, device_id, schedule_id, once_spec("Plan", moved, timezone)
        )
        # Signed for the moved time, sent with another prompt: refused.
        assert_refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={"prompt": "Other", "run_at": moved.isoformat(), "proof": proof},
                headers=headers,
            )
        )
        assert not consumed(settings, proof["challenge_id"])
        edited = client.patch(
            f"/v1/schedules/{schedule_id}",
            json={"run_at": moved.isoformat(), "proof": proof},
            headers=headers,
        )
        assert edited.status_code == 200, edited.text
        assert datetime.fromisoformat(edited.json()["run_at"]) == moved


def test_disable_downgrade_and_ask_risky_edits_need_no_proof(tmp_path: Path) -> None:
    client, _, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        schedule_id, _, _ = full_auto_schedule(client, headers, private, device_id)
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
    client, _, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        schedule_id = ask_risky_schedule(client, headers)
        fetched = client.get(f"/v1/schedules/{schedule_id}", headers=headers)
        run_at = datetime.fromisoformat(fetched.json()["run_at"])
        timezone = fetched.json()["timezone"]
        # The bare mode proof does not cover a content edit.
        challenge_id, nonce = new_challenge(client, headers)
        mode_signature = sign(
            private,
            device_id,
            f"schedule:{schedule_id}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        assert_refused(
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
        proof = edit_proof(
            client,
            headers,
            private,
            device_id,
            schedule_id,
            once_spec("Other", run_at, timezone),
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
