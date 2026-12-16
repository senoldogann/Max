"""Live Activity token uploads: start token per device, update token per run."""

from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api.app import create_app
from maxd.api.routes import VERSION_FEATURES
from maxd.privacy.erase import erase_max
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.db import connect
from maxd.store.live_activity_tokens import LiveActivityTokenStore

_START = "/v1/devices/me/live-activity-start-token"
_ACTIVITY = "/v1/runs/run-1/live-activity-token"


def _app(tmp_path: Path) -> tuple[httpx.Client, LiveActivityTokenStore, str, str]:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    devices = DeviceTokenStore(settings.database_path)
    phone, tablet = devices.create_device_token("phone"), devices.create_device_token("tablet")
    with closing(connect(settings.database_path)) as connection, connection:
        connection.execute(
            "INSERT INTO conversations (id, title, created_at) VALUES ('conv-1', NULL, 'now')"
        )
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at)"
            " VALUES ('run-1', 'conv-1', 'running', 'now')"
        )
    store = LiveActivityTokenStore(settings.database_path)
    return cast(httpx.Client, TestClient(app)), store, phone, tablet


def _headers(device: str) -> dict[str, str]:
    return {"X-Max-API": "3", "Authorization": f"Bearer {device}"}


def _put(
    client: httpx.Client, path: str, device: str, token: str, environment: str = "sandbox"
) -> httpx.Response:
    body = {"token": token, "environment": environment}
    return client.put(path, json=body, headers=_headers(device))


def _uploaded(tmp_path: Path) -> LiveActivityTokenStore:
    """Both token kinds uploaded by the phone (device 1)."""
    client, store, phone, _ = _app(tmp_path)
    with client:
        assert _put(client, _START, phone, "ab" * 32).status_code == 204
        assert _put(client, _ACTIVITY, phone, "cd" * 32).status_code == 204
    return store


def test_a_start_token_belongs_to_one_device_and_can_be_forgotten(tmp_path: Path) -> None:
    assert "live_activity" in VERSION_FEATURES  # the app gates its uploads on this
    client, store, phone, tablet = _app(tmp_path)
    with client:
        assert _put(client, _START, phone, "AB" * 32).status_code == 204
        assert [(t.token, t.environment) for t in store.start_targets()] == [("ab" * 32, "sandbox")]
        assert _put(client, _START, tablet, "ab" * 32, "production").status_code == 204
        [target] = store.start_targets()  # deduped onto the tablet (device 2)
        assert (target.device_id, target.token, target.environment) == (2, "ab" * 32, "production")
        gone = client.delete(_START, headers=_headers(tablet))
        assert gone.status_code == 204 and not gone.content
        assert store.start_targets() == []


def test_start_token_uploads_need_a_device_and_a_hex_token(tmp_path: Path) -> None:
    client, store, phone, _ = _app(tmp_path)
    with client:
        body = {"token": "ab" * 32, "environment": "sandbox"}
        assert client.put(_START, json=body).status_code == 401
        assert client.delete(_START).status_code == 401
        assert _put(client, _START, phone, "zz" * 32).status_code == 422
        assert _put(client, _ACTIVITY, phone, "ab").status_code == 422
        assert store.start_targets() == [] and store.activity_targets("run-1") == []


def test_an_activity_token_rotates_and_an_unknown_run_is_refused(tmp_path: Path) -> None:
    client, store, phone, tablet = _app(tmp_path)
    with client:
        assert _put(client, _ACTIVITY, phone, "cd" * 32, "production").status_code == 204
        [first] = store.activity_targets("run-1")
        assert (first.device_id, first.token, first.environment) == (1, "cd" * 32, "production")
        assert _put(client, _ACTIVITY, phone, "ef" * 32).status_code == 204
        assert [t.token for t in store.activity_targets("run-1")] == ["ef" * 32]
        assert _put(client, _ACTIVITY, tablet, "ef" * 32).status_code == 204
        [target] = store.activity_targets("run-1")  # deduped onto the tablet
        assert (target.device_id, target.token) == (2, "ef" * 32)
        missing = _put(client, "/v1/runs/nope/live-activity-token", phone, "cd" * 32)
        assert missing.status_code == 404


def test_tokens_apple_calls_gone_are_forgotten(tmp_path: Path) -> None:
    store = _uploaded(tmp_path)
    store.forget_start_token("ab" * 32)
    store.forget_activity_token("cd" * 32)
    assert store.start_targets() == [] and store.activity_targets("run-1") == []
    with closing(connect(store.database_path)) as connection:
        row = connection.execute(
            "SELECT live_activity_start_token, live_activity_environment FROM devices WHERE id = 1"
        ).fetchone()
    assert row == (None, None)


@pytest.mark.parametrize(
    "update",
    ["UPDATE devices SET revoked_at = 'now'", "UPDATE devices SET pending_until = 9999999999"],
)
def test_an_inactive_device_is_no_longer_a_target(tmp_path: Path, update: str) -> None:
    store = _uploaded(tmp_path)
    with closing(connect(store.database_path)) as connection, connection:
        connection.execute(update)
    assert store.start_targets() == [] and store.activity_targets("run-1") == []
    assert not store.set_start_token(1, "ab" * 32, "sandbox")
    assert not store.set_activity_token(1, "run-1", "cd" * 32, "sandbox")


def test_erase_deletes_activities_and_paired_start_tokens(tmp_path: Path) -> None:
    store = _uploaded(tmp_path)
    erase_max(Settings(data_dir=tmp_path))
    with closing(connect(store.database_path)) as connection:
        activities = connection.execute("SELECT COUNT(*) FROM live_activities").fetchone()
        paired = connection.execute(
            "SELECT live_activity_start_token FROM devices WHERE kind = 'paired'"
        ).fetchall()
    assert activities == (0,)
    assert paired and all(row == (None,) for row in paired)


def test_activity_rows_list_active_rows_and_delete_takes_exactly_the_pair(
    tmp_path: Path,
) -> None:
    _, store, _, _ = _app(tmp_path)
    with closing(connect(store.database_path)) as connection, connection:
        connection.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at)"
            " VALUES ('run-2', 'conv-1', 'running', 'now')"
        )
    assert store.set_activity_token(1, "run-2", "aa" * 32, "sandbox")
    assert store.set_activity_token(2, "run-1", "bb" * 32, "production")
    assert store.set_activity_token(1, "run-1", "cd" * 32, "sandbox")
    rows = store.activity_rows()
    assert [(r.device_id, r.run_id, r.token, r.environment) for r in rows] == [
        (1, "run-1", "cd" * 32, "sandbox"),
        (1, "run-2", "aa" * 32, "sandbox"),
        (2, "run-1", "bb" * 32, "production"),
    ]
    store.delete_activity(1, "run-1")
    assert [(r.device_id, r.run_id) for r in store.activity_rows()] == [(1, "run-2"), (2, "run-1")]


@pytest.mark.parametrize(
    "update",
    [
        "UPDATE devices SET revoked_at = 'now' WHERE id = 2",
        "UPDATE devices SET pending_until = 9999999999 WHERE id = 2",
    ],
)
def test_prune_removes_only_inactive_device_rows(tmp_path: Path, update: str) -> None:
    _, store, _, _ = _app(tmp_path)
    assert store.set_activity_token(1, "run-1", "cd" * 32, "sandbox")
    assert store.set_activity_token(2, "run-1", "ef" * 32, "sandbox")
    with closing(connect(store.database_path)) as connection, connection:
        connection.execute(update)
    assert [r.device_id for r in store.activity_rows()] == [1]  # inactive is invisible
    assert store.prune_inactive_activities() == 1
    assert [r.device_id for r in store.activity_rows()] == [1]
    assert store.prune_inactive_activities() == 0


def _clear(store: LiveActivityTokenStore) -> object:
    return store.clear_start_token(1)


def _forget_start(store: LiveActivityTokenStore) -> object:
    return store.forget_start_token("ab" * 32)


def _forget_activity(store: LiveActivityTokenStore) -> object:
    return store.forget_activity_token("cd" * 32)


def _delete(store: LiveActivityTokenStore) -> object:
    return store.delete_activity(1, "run-1")


def _rows(store: LiveActivityTokenStore) -> object:
    return store.activity_rows()


def _prune(store: LiveActivityTokenStore) -> object:
    return store.prune_inactive_activities()


@pytest.mark.parametrize("call", [_clear, _forget_start, _forget_activity, _delete, _rows, _prune])
def test_every_store_method_initializes_a_fresh_database(
    tmp_path: Path, call: Callable[[LiveActivityTokenStore], object]
) -> None:
    # A fresh path per method: the initialize cache is per file, so
    # reusing one path would mask a missing initialize.
    store = LiveActivityTokenStore(tmp_path / "fresh.db")
    assert call(store) in (False, None, [], 0)
