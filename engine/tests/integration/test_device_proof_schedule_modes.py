"""Device proof on the schedule mode route: Ask Risky to Full Auto.

A loosening needs the same proof as a policy loosening
(``docs/device-proof.md`` sections 3 and 4): a fresh challenge,
signed over the exact target, diff, revision ``none`` and purpose.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.schedules.models import schedule_create_proof_target
from support.schedule_proof import (
    ask_risky_schedule,
    assert_refused,
    consumed,
    device_seven,
    key_pair,
    new_challenge,
    pair_device,
    proof_app,
    schedule_mode,
    sign,
)

#: The nonce muse (task 166) and this task agreed on for the fixed vectors.
_AGREED_NONCE = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"


def test_schedule_challenge_then_loosen_succeeds_and_consumes(tmp_path: Path) -> None:
    client, settings, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        schedule_id = ask_risky_schedule(client, headers)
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
        assert loosened.json()["approval_mode"] == "full_auto"
    assert consumed(settings, challenge_id)


def test_schedule_replay_of_a_consumed_challenge_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        first = ask_risky_schedule(client, headers)
        challenge_id, nonce = new_challenge(client, headers)
        signature = sign(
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
        second = ask_risky_schedule(client, headers)
        replay = sign(
            private,
            device_id,
            f"schedule:{second}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        assert_refused(
            client.patch(
                f"/v1/schedules/{second}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": replay},
                },
                headers=headers,
            )
        )
        assert schedule_mode(client, headers, second) == "ask_risky"


def test_schedule_wrong_target_is_refused(tmp_path: Path) -> None:
    client, _, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        first = ask_risky_schedule(client, headers)
        second = ask_risky_schedule(client, headers)
        challenge_id, nonce = new_challenge(client, headers)
        wrong_target = sign(
            private,
            device_id,
            f"schedule:{first}",
            "ask_risky",
            "full_auto",
            "schedule_mode",
            nonce,
        )
        assert_refused(
            client.patch(
                f"/v1/schedules/{second}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": wrong_target},
                },
                headers=headers,
            )
        )
        assert schedule_mode(client, headers, second) == "ask_risky"


def test_schedule_proof_free_changes_still_work(tmp_path: Path) -> None:
    client, _, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        goal = client.post("/v1/goals", json={"title": "Goal", "category": "work"}, headers=headers)
        assert goal.status_code == 201
        run_at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
        # Born Full Auto needs proof (task 215); tightening and pausing
        # after that stay proof-free, which is what this test pins.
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
        assert_refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={"approval_mode": "full_auto"},
                headers=headers,
            )
        )
        assert schedule_mode(client, headers, schedule_id) == "ask_risky"


def test_schedule_loosening_with_another_change_is_422(tmp_path: Path) -> None:
    client, settings, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        schedule_id = ask_risky_schedule(client, headers)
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
    assert schedule_mode(client, headers, schedule_id) == "ask_risky"
    assert not consumed(settings, challenge_id)


def test_schedule_unenrolled_device_cannot_loosen(tmp_path: Path) -> None:
    client, _, local_auth = proof_app(tmp_path)
    private, _ = key_pair()
    with client:
        device_id, headers = pair_device(client, local_auth, "Old Phone", None)
        schedule_id = ask_risky_schedule(client, headers)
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
        assert_refused(
            client.patch(
                f"/v1/schedules/{schedule_id}",
                json={
                    "approval_mode": "full_auto",
                    "proof": {"challenge_id": challenge_id, "signature": signature},
                },
                headers=headers,
            )
        )
        assert schedule_mode(client, headers, schedule_id) == "ask_risky"


def test_schedule_agreed_canonical_vector(tmp_path: Path) -> None:
    """The exact bytes muse (task 166) signs, device 7, schedule 9.

    The byte form itself is pinned in tests/unit/test_device_proof.py;
    this test proves the engine accepts those bytes end to end.
    """
    client, settings, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    with client:
        device_id, headers = device_seven(client, local_auth, key_text)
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
        signature = sign(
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
