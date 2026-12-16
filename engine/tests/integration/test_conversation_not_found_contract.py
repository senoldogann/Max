"""The apps' contract for a chat that is gone: exactly this 404 answer.

The apps leave a chat that another device deleted only when maxd answers 404
with the detail `conversation not found` (MaxKit's
`conversationNotFoundDetail`); any other 404, such as a route an older engine
does not have, is not taken as a deletion. Found in the review of PR 325
(task 363): this pins the detail text so it cannot change unnoticed.
"""

from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.settings import Settings
from maxd.store import DeviceTokenStore

PATH = "/v1/conversations"
GONE = {"detail": "conversation not found"}


@pytest.fixture
def client(tmp_path: Path) -> httpx.Client:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings, None)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    return cast(
        httpx.Client,
        TestClient(
            app, headers={"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        ),
    )


def test_reading_the_messages_of_an_unknown_chat_answers_the_gone_detail(
    client: httpx.Client,
) -> None:
    with client:
        response = client.get(f"{PATH}/missing/messages")
    assert response.status_code == 404
    assert response.json() == GONE


def test_sending_into_an_unknown_chat_answers_the_gone_detail(client: httpx.Client) -> None:
    message_id = "8b9c3f0e-6a54-4c63-9d0e-2f5d7c1a4b21"
    with client:
        posted = client.post(f"{PATH}/missing/messages", json={"text": "hello"})
        put = client.put(f"{PATH}/missing/messages/{message_id}", json={"text": "hello"})
    assert posted.status_code == 404
    assert posted.json() == GONE
    assert put.status_code == 404
    assert put.json() == GONE


def test_deleting_an_unknown_chat_answers_the_gone_detail(client: httpx.Client) -> None:
    with client:
        response = client.delete(f"{PATH}/missing")
    assert response.status_code == 404
    assert response.json() == GONE
