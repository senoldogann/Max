"""A second device polling a turn that the first revises (task 750)."""

from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.providers.base import Done, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.attachments_api import wait_finished
from support.run_resume import TurnProvider, headers, wait_for


@pytest.mark.parametrize("edit", [True, False], ids=["edit", "ask-again"])
def test_revision_moves_token_without_adding_a_message_id(tmp_path: Path, edit: bool) -> None:
    """Review of d7a237a5: the end-of-stream read could see a new token
    but no new message id, leaving the other device on the old answer."""
    settings = Settings(data_dir=tmp_path)
    devices = DeviceTokenStore(settings.database_path)
    writer = headers(devices.create_device_token("writer"))
    reader = headers(devices.create_device_token("reader"))
    provider = TurnProvider([[TextDelta("old reply"), Done()], None])
    with cast(httpx.Client, TestClient(create_app(settings, provider))) as client:
        chat = client.post("/v1/conversations", headers=writer, json={}).json()["id"]
        path = f"/v1/conversations/{chat}"
        sent = client.post(f"{path}/messages", headers=writer, json={"text": "first"})
        wait_finished(settings, sent.json()["run_id"])
        old = client.get(f"{path}/messages", headers=reader).json()
        token = client.get(f"{path}/change", headers=reader).json()["change_token"]
        assert [row["text"] for row in old] == ["first", "old reply"]

        if edit:
            url = f"{path}/messages/{old[0]['id']}/edit"
            revised = client.post(url, headers=writer, json={"text": "new"})
        else:
            url = f"{path}/messages/{old[1]['id']}/regenerate"
            revised = client.post(url, headers=writer)
        assert revised.status_code == 201, revised.text
        wait_for(lambda: len(provider.calls) == 2, "revised answer to start")

        assert client.get(f"{path}/change", headers=reader).json()["change_token"] != token
        current = client.get(f"{path}/messages", headers=reader).json()
        assert [row["id"] for row in current] == [old[0]["id"]]
        assert current[0]["text"] == ("new" if edit else "first")
        assert current[0]["run_id"] == revised.json()["run_id"] != old[0]["run_id"]
        assert current[0]["run_state"] == "running"
