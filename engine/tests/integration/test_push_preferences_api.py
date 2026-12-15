"""Push switch routes: read, move, and the approval-waiting refusal (task 334)."""

import sqlite3
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.approvals.types import ApprovalRequest
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.push_preferences import PUSH_KINDS

_PATH = "/v1/push-preferences"


def _client(tmp_path: Path) -> tuple[httpx.Client, dict[str, str], Settings]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture phone")
    auth = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
    return cast(httpx.Client, TestClient(app)), auth, settings


def _waiting_approval(settings: Settings) -> None:
    database = settings.database_path
    conversation = ConversationStore(database).create_conversation("Send the report")
    run = RunStore(database).create_run(conversation.id)
    opened = ApprovalStore(database).open(
        ApprovalRequest(
            run.id,
            "fixture_send",
            "send",
            "Send: Send the report",
            {},
            categories=("send",),
        )
    )
    assert opened is not None and opened.status == "pending"


def _kinds(body: dict[str, object]) -> list[tuple[str, bool, str | None]]:
    rows = cast(list[dict[str, object]], body["kinds"])
    return [
        (str(row["kind"]), bool(row["enabled"]), cast(str | None, row["locked"])) for row in rows
    ]


def test_the_switches_need_the_device_token(tmp_path: Path) -> None:
    client, _, _ = _client(tmp_path)
    anonymous = cast(httpx.Client, TestClient(client.app))
    bad = {"X-Max-API": "3", "Authorization": "Bearer nope"}
    assert anonymous.get(_PATH).status_code == 401
    assert anonymous.get(_PATH, headers=bad).status_code == 401
    assert anonymous.put(f"{_PATH}/blocked", json={"enabled": False}).status_code == 401


def test_a_new_store_has_all_four_switches_on(tmp_path: Path) -> None:
    client, auth, _ = _client(tmp_path)
    answer = client.get(_PATH, headers=auth)
    assert answer.status_code == 200
    assert _kinds(answer.json()) == [(kind, True, None) for kind in PUSH_KINDS]


def test_a_switch_moves_and_is_remembered(tmp_path: Path) -> None:
    client, auth, _ = _client(tmp_path)
    expected = [(kind, kind != "blocked", None) for kind in PUSH_KINDS]
    moved = client.put(f"{_PATH}/blocked", json={"enabled": False}, headers=auth)
    assert moved.status_code == 200 and _kinds(moved.json()) == expected
    assert _kinds(client.get(_PATH, headers=auth).json()) == expected
    again = client.put(f"{_PATH}/blocked", json={"enabled": True}, headers=auth)
    assert _kinds(again.json())[2] == ("blocked", True, None)


def test_an_unknown_kind_or_bad_body_is_refused(tmp_path: Path) -> None:
    client, auth, _ = _client(tmp_path)
    assert client.put(f"{_PATH}/secret", json={"enabled": False}, headers=auth).status_code == 404
    assert client.put(f"{_PATH}/blocked", json={"enabled": "no"}, headers=auth).status_code == 422
    bad = {"enabled": False, "extra": 1}
    assert client.put(f"{_PATH}/blocked", json=bad, headers=auth).status_code == 422


def test_the_approval_switch_stays_on_while_an_approval_waits(tmp_path: Path) -> None:
    client, auth, settings = _client(tmp_path)
    _waiting_approval(settings)
    listed = client.get(_PATH, headers=auth).json()
    assert _kinds(listed)[0] == ("approval", True, "approval_waiting")

    refused = client.put(f"{_PATH}/approval", json={"enabled": False}, headers=auth)
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["code"] == "approval_waiting" and detail["kind"] == "approval"
    # The refusal wrote nothing: the switch is still on and no row was saved.
    still = client.get(_PATH, headers=auth).json()
    assert _kinds(still)[0] == ("approval", True, "approval_waiting")
    with sqlite3.connect(settings.database_path) as db:
        assert db.execute("SELECT COUNT(*) FROM push_preferences").fetchone() == (0,)

    with sqlite3.connect(settings.database_path) as db, db:
        db.execute("UPDATE approvals SET status = 'denied'")
    allowed = client.put(f"{_PATH}/approval", json={"enabled": False}, headers=auth)
    assert allowed.status_code == 200
    assert _kinds(allowed.json())[0] == ("approval", False, None)
