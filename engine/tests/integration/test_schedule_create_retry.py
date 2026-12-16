"""A retried schedule create reuses the client's intent id (task 761).

Found by dot's audit of main d7a237a5 (task 761): a lost create response
followed by an identical retry made two enabled one-off schedules, two
home chats and two queued runs.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx

from maxd.schedules.models import schedule_create_proof_target
from support.schedule_proof import (
    key_pair,
    new_challenge,
    pair_device,
    proof_app,
    sign,
)

_RUN_AT = (datetime.now(UTC) + timedelta(days=1)).replace(microsecond=0).isoformat()


def _once(client: httpx.Client, headers: dict[str, str], body: dict[str, object]) -> httpx.Response:
    return client.post(
        "/v1/schedules",
        json={"prompt": "Water the plants", "kind": "once", "run_at": _RUN_AT} | body,
        headers=headers,
    )


def test_an_identical_retry_answers_the_first_schedule(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 761)."""
    client, _, local_auth = proof_app(tmp_path)
    intent = str(uuid4())
    with client:
        _, headers = pair_device(client, local_auth, "Phone", None)
        first = _once(client, headers, {"id": intent})
        retry = _once(client, headers, {"id": intent})
        assert first.status_code == 201, first.text
        assert retry.status_code == 201, retry.text
        assert retry.json()["id"] == first.json()["id"]
        assert retry.json()["conversation_id"] == first.json()["conversation_id"]
        listed = client.get("/v1/schedules", headers=headers).json()
        assert [row["id"] for row in listed] == [first.json()["id"]]


def test_a_deliberate_duplicate_with_a_new_intent_still_creates(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 761)."""
    client, _, local_auth = proof_app(tmp_path)
    with client:
        _, headers = pair_device(client, local_auth, "Phone", None)
        first = _once(client, headers, {"id": str(uuid4())})
        second = _once(client, headers, {"id": str(uuid4())})
        third = _once(client, headers, {})
        assert {first.status_code, second.status_code, third.status_code} == {201}
        ids = {first.json()["id"], second.json()["id"], third.json()["id"]}
        assert len(ids) == 3
        assert len(client.get("/v1/schedules", headers=headers).json()) == 3


def test_an_intent_reused_for_another_spec_is_refused(tmp_path: Path) -> None:
    """Found by dot's audit of main d7a237a5 (task 761)."""
    client, _, local_auth = proof_app(tmp_path)
    intent = str(uuid4())
    with client:
        _, headers = pair_device(client, local_auth, "Phone", None)
        assert _once(client, headers, {"id": intent}).status_code == 201
        other = _once(client, headers, {"id": intent, "prompt": "Feed the cat"})
        assert other.status_code == 409, other.text
        assert len(client.get("/v1/schedules", headers=headers).json()) == 1


def test_a_full_auto_retry_answers_the_schedule_its_proof_made(tmp_path: Path) -> None:
    """The first proof is consumed; the retry still gets the schedule, not a 403.

    Found by dot's audit of main d7a237a5 (task 761).
    """
    client, _, local_auth = proof_app(tmp_path)
    private, key_text = key_pair()
    intent = str(uuid4())
    with client:
        device_id, headers = pair_device(client, local_auth, "Phone", key_text)
        challenge_id, nonce = new_challenge(client, headers)
        target = schedule_create_proof_target("Plan", None, "Europe/Helsinki", "full_auto")
        signature = sign(private, device_id, target, "none", "full_auto", "schedule_create", nonce)
        body: dict[str, object] = {
            "id": intent,
            "prompt": "Plan",
            "timezone": "Europe/Helsinki",
            "approval_mode": "full_auto",
            "proof": {"challenge_id": challenge_id, "signature": signature},
        }
        first = _once(client, headers, body)
        retry = _once(client, headers, body)
        assert first.status_code == 201, first.text
        assert retry.status_code == 201, retry.text
        assert retry.json()["id"] == first.json()["id"]
        assert len(client.get("/v1/schedules", headers=headers).json()) == 1
