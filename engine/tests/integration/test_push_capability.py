"""Task 952: /version reports an installed notifier, not configured APNs."""

import json
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.approvals.broker import ApprovalBroker
from maxd.json_types import JsonObject
from maxd.notify.notifier import PushNotifier
from maxd.run_watchers import RunWatchers
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.goals import ScheduleStore
from maxd.store.push_preferences import PushPreferenceStore
from support import api_compat_baseline as _b
from support.push_fixture import RecordingSender


def _check(client: TestClient, *, configured: bool, running: bool) -> None:
    response = client.get("/v1/version")
    assert response.status_code == 200
    body = cast(JsonObject, response.json())
    assert body["push_available"] is configured
    assert body.get("push_notifier_running") is running


@pytest.mark.parametrize("configured", [True, False])
def test_version_capability_follows_the_installed_notifier(
    tmp_path: Path, configured: bool
) -> None:
    """Task 952: configured OpenCode Go had no installed notifier but offered a prompt."""
    settings = Settings(
        data_dir=tmp_path,
        provider="opencode-go",
        apns_key_id="FIXTURE01" if configured else "",
        apns_team_id="FIXTURE02" if configured else "",
        apns_topic="example.fixture" if configured else "",
    )
    assert settings.apns_configured is configured
    app = create_app(settings, None)
    tokens = DeviceTokenStore(settings.database_path)
    phone = tokens.create_device_token("local test fixture")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {phone}"}
    broker = cast(ApprovalBroker, app.state.approval_broker)
    sender = RecordingSender("sent")
    with (
        TestClient(app, headers=headers) as local,
        TestClient(cast(FastAPI, app.state.tailnet_app), headers=headers) as tailnet,
    ):
        for client in (local, tailnet):
            _check(client, configured=configured, running=False)
        # The paired phone can prepare for future delivery while the sender is off.
        response = tailnet.put(
            "/v1/devices/me/push-token", json={"token": "ab" * 32, "environment": "sandbox"}
        )
        assert response.status_code == 204
        assert [target.token for target in tokens.push_targets()] == ["ab" * 32]

        # Install the in-process fake after route registration, as at real startup.
        broker.notify = PushNotifier(
            sender,
            tokens,
            ScheduleStore(settings.database_path),
            broker.timeout_seconds,
            RunWatchers(),
            PushPreferenceStore(settings.database_path),
        )
        for client in (local, tailnet):
            _check(client, configured=configured, running=True)
        broker.notify = None
        _check(tailnet, configured=configured, running=False)
    assert not sender.sent


def test_push_capability_keeps_the_stable_version_contract() -> None:
    """Older decoders retain the legacy hint; the new field stays optional."""
    stable, _ = _b.baseline(_b.newest_stable_tag())
    current = cast(JsonObject, json.loads((_b.REPO / "engine/openapi.json").read_text()))
    before, after = _version_schema(stable), _version_schema(current)
    prior_fields = cast(JsonObject, before["properties"])
    new_fields = cast(JsonObject, after["properties"])
    assert before.get("additionalProperties") is not False
    assert new_fields["push_available"] == prior_fields["push_available"]
    assert after["required"] == before["required"]
    assert "push_notifier_running" not in cast(list[str], after["required"])


def _version_schema(schema: JsonObject) -> JsonObject:
    components = cast(JsonObject, schema["components"])
    return cast(JsonObject, cast(JsonObject, components["schemas"])["VersionOut"])
