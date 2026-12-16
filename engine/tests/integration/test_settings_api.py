"""Settings HTTP routes: masking, atomic save, restart, listener and run rules."""

import asyncio
import json
import socket
import threading
import time
from pathlib import Path
from typing import cast

import httpx
from fastapi import FastAPI

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.api.listeners import serve_sockets
from maxd.api.settings import RestartSignal
from maxd.settings import FILE_KEYS, Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.local_token import ensure_local_token
from support.waits import HANG_GUARD_SECONDS

FILE = "settings.json"
FULL: dict[str, object] = {
    "version": 1,
    "provider": "opencode-go",
    "opencode_go_model": "glm-file",
    "claude_model": "haiku",
    "claude_effort": "low",
    "public_url": "https://max.example.test:8443",
    "tailnet_port": 9000,
    "apns_key_id": "KEY1234567",
    "apns_team_id": "TEAM123456",
    "apns_topic": "test.max.engine",
    "instant_commands": 0,
}


def _app(tmp_path: Path) -> tuple[FastAPI, dict[str, str]]:
    settings = Settings.load({"MAX_DATA_DIR": str(tmp_path)})
    application = create_app(settings, None)
    token = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    return application, {
        "X-Max-API": str(API_VERSION),
        "Authorization": f"Bearer {token.read_text().strip()}",
    }


def _client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://local.test")


def _restarts(app: FastAPI) -> list[bool]:
    calls: list[bool] = []
    cast(RestartSignal, app.state.restart_signal).attach(lambda: calls.append(True))
    return calls


def _phone_auth(app: FastAPI) -> dict[str, str]:
    paired = DeviceTokenStore(cast(Settings, app.state.settings).database_path)
    return {
        "X-Max-API": str(API_VERSION),
        "Authorization": f"Bearer {paired.create_device_token('phone')}",
    }


def _bound() -> socket.socket:
    """A loopback listener on a free port, kept open and handed to the server:
    closing it and binding the number again would race with other tests."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    return sock


def _port(sock: socket.socket) -> int:
    return cast(tuple[str, int], sock.getsockname())[1]


def test_put_stops_the_server_so_launchd_starts_it_again(tmp_path: Path) -> None:
    with _bound() as local, _bound() as phone:
        _put_restarts(tmp_path, local, phone)


def _put_restarts(tmp_path: Path, local: socket.socket, phone: socket.socket) -> None:
    local_port = _port(local)
    settings = Settings(data_dir=tmp_path, port=local_port, tailnet_port=_port(phone))
    app = create_app(settings, None)
    tail = cast(FastAPI, app.state.tailnet_app)
    token = ensure_local_token(DeviceTokenStore(settings.database_path), tmp_path)
    server = threading.Thread(
        target=lambda: asyncio.run(serve_sockets([local, phone], settings.tailnet_port, app, tail)),
        daemon=True,
    )
    server.start()
    client = httpx.Client(
        base_url=f"http://127.0.0.1:{local_port}", timeout=HANG_GUARD_SECONDS, trust_env=False
    )
    try:
        deadline = time.monotonic() + HANG_GUARD_SECONDS
        while True:
            try:
                if client.get("/v1/health", timeout=HANG_GUARD_SECONDS).status_code == 200:
                    break
            except httpx.TransportError:
                pass
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.05)
        response = client.put(
            "/v1/settings",
            headers={
                "X-Max-API": str(API_VERSION),
                "Authorization": f"Bearer {token.read_text().strip()}",
            },
            json={"apns_topic": "prod.max.engine"},
            timeout=HANG_GUARD_SECONDS,
        )
        assert response.status_code == 200
        assert response.json()["restart_follows"] is True
    finally:
        client.close()
    server.join(timeout=HANG_GUARD_SECONDS)
    assert not server.is_alive()


def test_get_reports_values_and_masks_the_apns_ids(tmp_path: Path) -> None:
    (tmp_path / FILE).write_text(json.dumps(FULL), encoding="utf-8")
    app, auth = _app(tmp_path)

    async def check() -> None:
        async with _client(app) as mac:
            response = await mac.get("/v1/settings", headers=auth)
            assert response.status_code == 200
            body = response.json()
            assert body["values"] == {
                "provider": "opencode-go",
                "opencode_go_model": "glm-file",
                "claude_model": "haiku",
                "claude_effort": "low",
                "public_url": "https://max.example.test:8443",
                "tailnet_port": 9000,
                "apns_key_id": "***4567",
                "apns_team_id": "***3456",
                "apns_topic": "test.max.engine",
                "instant_commands": 0,
            }
            assert body["sources"] == dict.fromkeys(FILE_KEYS, "file")
            assert body["file_problem"] is None
            assert "KEY1234567" not in response.text
            assert "TEAM123456" not in response.text

    asyncio.run(check())


def test_only_the_mac_listener_and_the_local_device_reach_settings(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)
    tail = cast(FastAPI, app.state.tailnet_app)
    paired = DeviceTokenStore(cast(Settings, app.state.settings).database_path)
    paired_auth = {
        "X-Max-API": str(API_VERSION),
        "Authorization": f"Bearer {paired.create_device_token('phone')}",
    }

    async def check() -> None:
        async with _client(app) as mac, _client(tail) as phone:
            assert (await mac.get("/v1/settings")).status_code == 401
            body = {"apns_topic": "test.max.engine"}
            assert (await phone.get("/v1/settings", headers=auth)).status_code == 404
            assert (await phone.put("/v1/settings", headers=auth, json=body)).status_code == 404
            assert (await mac.get("/v1/settings", headers=paired_auth)).status_code == 403
            assert (
                await mac.put("/v1/settings", headers=paired_auth, json=body)
            ).status_code == 403

    asyncio.run(check())


def test_put_merges_the_file_and_asks_for_a_restart(tmp_path: Path) -> None:
    (tmp_path / FILE).write_text(json.dumps(FULL), encoding="utf-8")
    app, auth = _app(tmp_path)
    calls = _restarts(app)
    body = {"apns_topic": "prod.max.engine", "tailnet_port": 9020}

    async def check() -> None:
        async with _client(app) as mac:
            response = await mac.put("/v1/settings", headers=auth, json=body)
            assert response.status_code == 200
            assert response.json() == {
                "restart_follows": True,
                "path": str(tmp_path / FILE),
            }
            assert calls == [True]

    asyncio.run(check())
    path = tmp_path / FILE
    assert json.loads(path.read_text(encoding="utf-8")) == {**FULL, **body}
    assert path.stat().st_mode & 0o777 == 0o600
    assert not [entry for entry in tmp_path.iterdir() if entry.name.startswith(".settings-")]


def test_invalid_values_change_nothing(tmp_path: Path) -> None:
    path = tmp_path / FILE
    path.write_text(json.dumps(FULL), encoding="utf-8")
    before = path.read_bytes()
    app, auth = _app(tmp_path)
    calls = _restarts(app)
    bodies = (
        {"provider": "scripted"},
        {"apns_key_id": "***4567"},
        {"tailnet_port": 443},
        {"claude_effort": "max"},
        {"claude_model": "opus; rm -rf /"},
        {"host": "0.0.0.0"},
        {"version": 2},
    )

    async def check() -> None:
        async with _client(app) as mac:
            for body in bodies:
                response = await mac.put("/v1/settings", headers=auth, json=body)
                assert response.status_code == 422, body
                assert path.read_bytes() == before
            assert calls == []

    asyncio.run(check())


def test_get_reports_a_broken_file_and_a_put_repairs_it(tmp_path: Path) -> None:
    path = tmp_path / FILE
    path.write_text("{", encoding="utf-8")
    app, auth = _app(tmp_path)

    async def check() -> None:
        async with _client(app) as mac:
            before = (await mac.get("/v1/settings", headers=auth)).json()
            assert before["file_problem"]["path"] == str(path)
            assert before["file_problem"]["setting"] is None
            assert "JSON" in before["file_problem"]["reason"]
            assert before["values"]["provider"] == "claude-subscription"
            saved = await mac.put(
                "/v1/settings", headers=auth, json={"apns_topic": "test.max.engine"}
            )
            assert saved.status_code == 200
            after = (await mac.get("/v1/settings", headers=auth)).json()
            assert after["file_problem"] is None

    asyncio.run(check())
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 1,
        "apns_topic": "test.max.engine",
    }


def test_get_reports_invalid_utf8_and_a_put_repairs_it(tmp_path: Path) -> None:
    path = tmp_path / FILE
    path.write_bytes(b'{"version": 1, "provider": "\xff"}')
    app, auth = _app(tmp_path)

    async def check() -> None:
        async with _client(app) as mac:
            before = (await mac.get("/v1/settings", headers=auth)).json()
            assert before["file_problem"]["path"] == str(path)
            assert before["file_problem"]["setting"] is None
            assert "UTF-8" in before["file_problem"]["reason"]
            assert before["values"]["provider"] == "claude-subscription"
            saved = await mac.put("/v1/settings", headers=auth, json={"provider": "opencode-go"})
            assert saved.status_code == 200
            after = (await mac.get("/v1/settings", headers=auth)).json()
            assert after["file_problem"] is None

    asyncio.run(check())
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 1,
        "provider": "opencode-go",
    }


def test_put_refuses_while_a_run_is_active(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)
    settings = cast(Settings, app.state.settings)
    conversation = ConversationStore(settings.database_path).create_conversation(None)
    RunStore(settings.database_path).create_run(conversation.id)
    calls = _restarts(app)
    path = tmp_path / FILE

    async def check() -> None:
        async with _client(app) as mac:
            refused = await mac.put("/v1/settings", headers=auth, json={"apns_topic": "x"})
            assert refused.status_code == 409
            assert not path.exists()
            forced = await mac.put(
                "/v1/settings", headers=auth, json={"apns_topic": "x", "restart_now": True}
            )
            assert forced.status_code == 200
            assert calls == [True]

    asyncio.run(check())
    assert json.loads(path.read_text(encoding="utf-8")) == {"version": 1, "apns_topic": "x"}


def test_message_after_settings_restart_is_refused(tmp_path: Path) -> None:
    """State machine audit (task 409), finding M92: after a settings PUT
    without restart_now, a message arriving before the server stops was
    accepted and then cancelled by the restart it should have been
    protected from."""
    app, auth = _app(tmp_path)
    settings = cast(Settings, app.state.settings)
    conversation = ConversationStore(settings.database_path).create_conversation(None)
    calls = _restarts(app)

    async def check() -> None:
        async with _client(app) as mac:
            saved = await mac.put("/v1/settings", headers=auth, json={"apns_topic": "x"})
            assert saved.status_code == 200
            assert calls == [True]
            refused = await mac.post(
                f"/v1/conversations/{conversation.id}/messages",
                headers=auth,
                json={"text": "hello"},
            )
            assert refused.status_code == 503

    asyncio.run(check())
    assert RunStore(settings.database_path).list_runs(conversation.id) == []
    assert ConversationStore(settings.database_path).list_messages(conversation.id) == []


def test_put_saves_the_claude_model_and_effort(tmp_path: Path) -> None:
    app, auth = _app(tmp_path)
    calls = _restarts(app)
    path = tmp_path / FILE

    async def check() -> None:
        async with _client(app) as mac:
            saved = await mac.put(
                "/v1/settings/claude",
                headers=auth,
                json={"claude_model": "haiku", "claude_effort": "high"},
            )
            assert saved.status_code == 200
            # A JSON null puts both back to the CLI's own choice.
            cleared = await mac.put(
                "/v1/settings/claude",
                headers=auth,
                json={"claude_model": None, "claude_effort": None},
            )
            assert cleared.status_code == 200

    asyncio.run(check())
    assert calls == [True, True]
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "version": 1,
        "claude_model": "",
        "claude_effort": "default",
    }


def test_previous_settings_route_keeps_its_request_shape(tmp_path: Path) -> None:
    """API 3's existing route never accepts the feature-specific keys."""
    app, auth = _app(tmp_path)

    async def check() -> None:
        async with _client(app) as mac:
            old = await mac.put("/v1/settings", headers=auth, json={"claude_model": "haiku"})
            assert old.status_code == 422
            for body in ({"claude_effort": "max"}, {"claude_model": "not a model"}):
                refused = await mac.put("/v1/settings/claude", headers=auth, json=body)
                assert refused.status_code == 422
            version = await mac.get("/v1/version", headers=auth)
            assert version.json()["api_version"] == 3
            assert "claude_model_choice" in version.json()["features"]

    asyncio.run(check())
    assert not (tmp_path / FILE).exists()


def test_phone_reads_and_writes_only_the_claude_choice(tmp_path: Path) -> None:
    (tmp_path / FILE).write_text(json.dumps(FULL), encoding="utf-8")
    app, _auth = _app(tmp_path)
    phone_auth = _phone_auth(app)
    calls = _restarts(app)

    async def check() -> None:
        async with _client(cast(FastAPI, app.state.tailnet_app)) as phone, _client(app) as mac:
            assert (await phone.get("/v1/settings/claude-choice")).status_code == 401
            read = await phone.get("/v1/settings/claude-choice", headers=phone_auth)
            assert read.status_code == 200
            assert read.json() == {"claude_model": "haiku", "claude_effort": "low"}
            saved = await phone.put(
                "/v1/settings/claude-choice",
                headers=phone_auth,
                json={"claude_model": "sonnet", "claude_effort": "high"},
            )
            assert saved.status_code == 200
            assert saved.json() == {"claude_model": "sonnet", "claude_effort": "high"}
            cleared = await phone.put(
                "/v1/settings/claude-choice",
                headers=phone_auth,
                json={"claude_model": "", "claude_effort": "default"},
            )
            assert cleared.status_code == 200
            # The Mac-only settings routes stay on the Mac listener and token.
            assert (await phone.get("/v1/settings", headers=phone_auth)).status_code == 404
            assert (
                await phone.put(
                    "/v1/settings/claude", headers=phone_auth, json={"claude_model": "haiku"}
                )
            ).status_code == 404
            assert (
                await mac.put(
                    "/v1/settings/claude", headers=phone_auth, json={"claude_model": "haiku"}
                )
            ).status_code == 403

    asyncio.run(check())
    assert calls == [True, True]
    assert json.loads((tmp_path / FILE).read_text(encoding="utf-8")) == {
        **FULL,
        "claude_model": "",
        "claude_effort": "default",
    }


def test_phone_claude_choice_route_refuses_other_settings_fields(tmp_path: Path) -> None:
    path = tmp_path / FILE
    path.write_text(json.dumps(FULL), encoding="utf-8")
    before = path.read_bytes()
    app, _auth = _app(tmp_path)
    phone_auth = _phone_auth(app)
    calls = _restarts(app)
    extras = {
        "provider": "opencode-go",
        "opencode_go_model": "glm",
        "public_url": "https://evil.test",
        "tailnet_port": 9001,
        "apns_key_id": "KEY",
        "apns_team_id": "TEAM",
        "apns_topic": "topic",
        "instant_commands": 0,
        "path": "/tmp/claude",
    }

    async def check() -> None:
        async with _client(cast(FastAPI, app.state.tailnet_app)) as phone:
            for key, value in extras.items():
                body = {"claude_model": "haiku", "claude_effort": "low", key: value}
                refused = await phone.put(
                    "/v1/settings/claude-choice", headers=phone_auth, json=body
                )
                assert refused.status_code == 422, key
            for body in (
                {"claude_model": "opus; rm -rf /", "claude_effort": "low"},
                {"claude_model": "haiku", "claude_effort": "max"},
                {"claude_model": "haiku"},
            ):
                refused = await phone.put(
                    "/v1/settings/claude-choice", headers=phone_auth, json=body
                )
                assert refused.status_code == 422, body
            read = await phone.get("/v1/settings/claude-choice", headers=phone_auth)
            assert set(read.json()) == {"claude_model", "claude_effort"}

    asyncio.run(check())
    assert calls == []
    assert path.read_bytes() == before


def test_instant_commands_switch_answers_a_paired_phone(tmp_path: Path) -> None:
    """Task 698: both apps show the switch, so its route is a device
    route; the settings routes stay Mac-only (above)."""
    app, _auth = _app(tmp_path)
    tail = cast(FastAPI, app.state.tailnet_app)
    paired = DeviceTokenStore(cast(Settings, app.state.settings).database_path)
    phone_auth = {
        "X-Max-API": "3",
        "Authorization": f"Bearer {paired.create_device_token('phone')}",
    }
    calls = _restarts(app)

    async def check() -> None:
        async with _client(tail) as phone:
            read = await phone.get("/v1/settings/instant-commands", headers=phone_auth)
            assert read.status_code == 200
            assert read.json() == {"instant_commands": 1}
            saved = await phone.put(
                "/v1/settings/instant-commands",
                headers=phone_auth,
                json={"instant_commands": 0},
            )
            assert saved.status_code == 200
            assert saved.json()["restart_follows"] is True
            refused = await phone.put(
                "/v1/settings/instant-commands",
                headers=phone_auth,
                json={"instant_commands": 2},
            )
            assert refused.status_code == 422

    asyncio.run(check())
    assert calls == [True]
    assert json.loads((tmp_path / FILE).read_text(encoding="utf-8")) == {
        "version": 1,
        "instant_commands": 0,
    }
