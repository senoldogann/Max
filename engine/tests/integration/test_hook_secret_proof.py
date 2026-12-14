"""Arming a hook on a Full Auto schedule needs the device proof that
creating or editing one needs; an Ask Risky schedule rotates by bearer.

Found in review-511-r1 finding 1: rotate took only a device token, so a
bearer could put a remote trigger on a Full Auto schedule."""

from pathlib import Path
from typing import cast

import httpx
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


def test_rotating_an_ask_risky_schedules_hook_needs_no_proof(tmp_path: Path) -> None:
    client, settings, local, secrets = _app(tmp_path)
    _, key_text = key_pair()
    _, headers = pair_device(client, local, "Phone", key_text)
    schedule_id = ask_risky_schedule(client, headers)
    challenge_id, _ = new_challenge(client, headers)
    rotated = client.post(
        f"/v1/schedules/{schedule_id}/hook-secret",
        json={"proof": {"challenge_id": challenge_id, "signature": "AA"}},
        headers=headers,
    )
    assert rotated.status_code == 201, rotated.text
    assert schedule_id in secrets.values
    # A proof on an Ask Risky rotation is ignored, never consumed.
    assert not consumed(settings, challenge_id)
