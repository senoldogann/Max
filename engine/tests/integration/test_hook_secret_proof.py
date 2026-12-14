"""Arming a hook on a Full Auto schedule needs the device proof that
creating or editing one needs; an Ask Risky schedule rotates by bearer.

Found in review-511-r1 finding 1: rotate took only a device token, so a
bearer could put a remote trigger on a Full Auto schedule. Review-511-r2
finding 3: a hook armed before the switch to Full Auto survived it."""

from pathlib import Path
from typing import cast

import httpx
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from maxd.api.app import create_app_with_hook_secrets
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.local_token import ensure_local_token
from support.hook_fixture import FakeHookSecrets
from support.schedule_proof import (
    ask_risky_schedule,
    assert_refused,
    consumed,
    full_auto_schedule,
    key_pair,
    new_challenge,
    pair_device,
    sign,
)


def _app(tmp_path: Path) -> tuple[httpx.Client, Settings, dict[str, str], FakeHookSecrets]:
    settings = Settings(data_dir=tmp_path)
    secrets = FakeHookSecrets()
    app = create_app_with_hook_secrets(settings, None, secrets)
    file = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    local = {"X-Max-API": "3", "Authorization": f"Bearer {file.read_text().strip()}"}
    return cast(httpx.Client, TestClient(app)), settings, local, secrets


def test_rotating_a_full_auto_schedules_hook_needs_device_proof(tmp_path: Path) -> None:
    client, settings, local, secrets = _app(tmp_path)
    private, key_text = key_pair()
    device_id, headers = pair_device(client, local, "Phone", key_text)
    schedule_id, _, _ = full_auto_schedule(client, headers, private, device_id)
    url = f"/v1/schedules/{schedule_id}/hook-secret"

    assert_refused(client.post(url, headers=headers))
    assert secrets.values == {}

    # A proof for another purpose or another schedule does not arm it.
    challenge_id, nonce = new_challenge(client, headers)
    wrong = sign(private, device_id, "schedule:other", "none", "hook_secret", "hook_secret", nonce)
    refused = client.post(
        url, json={"proof": {"challenge_id": challenge_id, "signature": wrong}}, headers=headers
    )
    assert_refused(refused)
    assert secrets.values == {}

    challenge_id, nonce = new_challenge(client, headers)
    signature = sign(
        private, device_id, f"schedule:{schedule_id}", "none", "hook_secret", "hook_secret", nonce
    )
    rotated = client.post(
        url, json={"proof": {"challenge_id": challenge_id, "signature": signature}}, headers=headers
    )
    assert rotated.status_code == 201, rotated.text
    assert secrets.values == {schedule_id: rotated.json()["secret"]}
    assert consumed(settings, challenge_id)


def _hook_proof(
    client: httpx.Client,
    headers: dict[str, str],
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    schedule_id: str,
) -> tuple[str, dict[str, object]]:
    challenge_id, nonce = new_challenge(client, headers)
    signature = sign(
        private, device_id, f"schedule:{schedule_id}", "none", "hook_secret", "hook_secret", nonce
    )
    return challenge_id, {"proof": {"challenge_id": challenge_id, "signature": signature}}


def _loosen(
    client: httpx.Client,
    headers: dict[str, str],
    private: ec.EllipticCurvePrivateKey,
    device_id: int,
    schedule_id: str,
) -> httpx.Response:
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
    return client.patch(
        f"/v1/schedules/{schedule_id}",
        json={
            "approval_mode": "full_auto",
            "proof": {"challenge_id": challenge_id, "signature": signature},
        },
        headers=headers,
    )


def test_rotating_an_ask_risky_schedules_hook_needs_no_proof(tmp_path: Path) -> None:
    client, _, local, secrets = _app(tmp_path)
    _, key_text = key_pair()
    _, headers = pair_device(client, local, "Phone", key_text)
    schedule_id = ask_risky_schedule(client, headers)
    rotated = client.post(f"/v1/schedules/{schedule_id}/hook-secret", headers=headers)
    assert rotated.status_code == 201, rotated.text
    assert schedule_id in secrets.values


def test_a_proof_sent_with_an_ask_risky_rotation_is_consumed(tmp_path: Path) -> None:
    """review-511-r2 finding 3: a proof sent with an Ask Risky rotation was ignored and
    stayed valid, so after the schedule was loosened the same proof armed the hook of a
    Full Auto schedule. It is now verified and consumed, and a bad one is refused."""
    client, settings, local, secrets = _app(tmp_path)
    private, key_text = key_pair()
    device_id, headers = pair_device(client, local, "Phone", key_text)
    schedule_id = ask_risky_schedule(client, headers)
    url = f"/v1/schedules/{schedule_id}/hook-secret"

    challenge_id, _ = new_challenge(client, headers)
    bad = {"proof": {"challenge_id": challenge_id, "signature": "AA"}}
    assert_refused(client.post(url, json=bad, headers=headers))
    assert secrets.values == {}
    assert not consumed(settings, challenge_id)

    challenge_id, body = _hook_proof(client, headers, private, device_id, schedule_id)
    rotated = client.post(url, json=body, headers=headers)
    assert rotated.status_code == 201, rotated.text
    assert consumed(settings, challenge_id)

    assert _loosen(client, headers, private, device_id, schedule_id).status_code == 200
    assert_refused(client.post(url, json=body, headers=headers))
    assert secrets.values == {}


def test_switching_to_full_auto_disarms_a_hook_armed_without_proof(tmp_path: Path) -> None:
    """review-511-r2 finding 3: a bearer armed the hook while the schedule was Ask Risky,
    the owner then loosened it to Full Auto, and the secret armed without proof kept
    starting runs. The switch now deletes the secret; the owner re-arms with a proof."""
    client, _, local, secrets = _app(tmp_path)
    private, key_text = key_pair()
    device_id, headers = pair_device(client, local, "Phone", key_text)
    schedule_id = ask_risky_schedule(client, headers)
    url = f"/v1/schedules/{schedule_id}/hook-secret"
    assert client.post(url, headers=headers).status_code == 201

    loosened = _loosen(client, headers, private, device_id, schedule_id)
    assert loosened.status_code == 200, loosened.text
    assert loosened.json()["approval_mode"] == "full_auto"
    assert loosened.json()["hook_enabled"] is False
    assert secrets.values == {}

    _, body = _hook_proof(client, headers, private, device_id, schedule_id)
    rearmed = client.post(url, json=body, headers=headers)
    assert rearmed.status_code == 201, rearmed.text
    assert secrets.values == {schedule_id: rearmed.json()["secret"]}


def test_an_edit_that_keeps_full_auto_leaves_the_hook_armed(tmp_path: Path) -> None:
    """review-511-r2 finding 3: only the switch to Full Auto disarms; switching a Full
    Auto schedule off keeps the hook the owner armed with a proof."""
    client, _, local, secrets = _app(tmp_path)
    private, key_text = key_pair()
    device_id, headers = pair_device(client, local, "Phone", key_text)
    schedule_id, _, _ = full_auto_schedule(client, headers, private, device_id)
    _, body = _hook_proof(client, headers, private, device_id, schedule_id)
    url = f"/v1/schedules/{schedule_id}/hook-secret"
    assert client.post(url, json=body, headers=headers).status_code == 201
    paused = client.patch(f"/v1/schedules/{schedule_id}", json={"enabled": False}, headers=headers)
    assert paused.status_code == 200, paused.text
    assert schedule_id in secrets.values
