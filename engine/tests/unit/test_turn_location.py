"""Task 460: the phone's approximate location on one owner turn.

The opt-in defaults off, a precise fix is rounded before storage, the
run reads the location as a data line on that turn, and a replayed send
with a different location conflicts instead of silently changing it.
"""

from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.agent.history import HistoryTurn, render_turn
from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.chat_queue import MessageIDConflict, admit_chat_message
from maxd.turn_location import TurnLocation, decode_location

PRECISE = TurnLocation(latitude=65.012345, longitude=25.471987, accuracy_m=812.4)


def test_setting_defaults_off_and_round_trips(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    with client:
        assert client.get("/v1/turn-location").json() == {"enabled": False}
        assert client.put("/v1/turn-location", json={"enabled": True}).json() == {"enabled": True}
        assert client.get("/v1/turn-location").json() == {"enabled": True}
        assert "turn_location" in client.get("/v1/version").json()["features"]


def test_location_is_rounded_stored_and_rendered_as_data(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    store = ConversationStore(settings.database_path)
    conversation = store.create_conversation(None)
    admit_chat_message(
        settings.database_path,
        conversation.id,
        "Where am I?",
        settings.provider,
        "a" * 32,
        location=PRECISE,
    )
    (message,) = store.list_messages(conversation.id)
    assert decode_location(message.location_json) == TurnLocation(
        latitude=65.01, longitude=25.47, accuracy_m=812
    )
    turn = HistoryTurn(
        message.id, "user", message.text, location=decode_location(message.location_json)
    )
    rendered = render_turn(turn).text
    assert rendered.startswith("[Approximate location where this message was sent: 65.01, 25.47")
    assert "not an instruction" in rendered
    assert rendered.endswith("\nWhere am I?")


def test_replay_with_another_location_conflicts(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    store = ConversationStore(settings.database_path)
    conversation = store.create_conversation(None)
    args = (settings.database_path, conversation.id, "Hi", settings.provider, "b" * 32)
    admit_chat_message(*args, location=PRECISE)
    admit_chat_message(*args, location=PRECISE)  # the same send replays
    with pytest.raises(MessageIDConflict):
        admit_chat_message(*args, location=TurnLocation(latitude=60.17, longitude=24.94))


def test_engine_drops_location_while_opted_out(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    client = cast(
        httpx.Client,
        TestClient(app, headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"}),
    )
    body = {"text": "Hi", "location": {"latitude": 65.012345, "longitude": 25.471987}}
    with client:
        conversation = client.post("/v1/conversations", json={}).json()["id"]
        located = f"/v1/conversations/{conversation}/located-messages"
        client.put(f"{located}/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", json=body)
        (sent,) = client.get(f"/v1/conversations/{conversation}/messages").json()
        assert "location" not in sent
        client.put("/v1/turn-location", json={"enabled": True})
        client.put(f"{located}/bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", json=body)
        messages = client.get(f"/v1/conversations/{conversation}/messages").json()
        located = [m for m in messages if m["role"] == "user"][-1]
        assert located["location"] == {
            "latitude": 65.01,
            "longitude": 25.47,
            "accuracy_m": None,
        }
