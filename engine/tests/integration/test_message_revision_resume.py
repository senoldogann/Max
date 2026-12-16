"""Editing or asking again a turn whose answer came from resumed runs.

Found in dot's audit of main d7a237a5 (msg 6848, finding 1), task 726:
revising an earlier turn ignored resume roots, so a reply from a resumed
run jumped ahead as an unlinked message and survived the cut; asking that
reply again refused with "there is no message to ask again".
"""

from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.providers.base import Done, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from support.attachments_api import wait_finished
from support.run_resume import TurnProvider, headers, wait_for
from support.turns import owner_text


def _twice_resumed_chat(
    settings: Settings, token: str, reply: str, final: TurnProvider
) -> tuple[str, list[dict[str, object]]]:
    """One chat whose first run and first resume are cut off, then resumed
    again by ``final``, which answers with ``reply``."""
    first = TurnProvider([None])
    with cast(httpx.Client, TestClient(create_app(settings, first), headers=headers(token))) as c:
        chat = c.post("/v1/conversations", json={}).json()["id"]
        sent = c.post(f"/v1/conversations/{chat}/messages", json={"text": "first"})
        assert sent.status_code == 201
        run1 = sent.json()["run_id"]
        wait_for(lambda: bool(first.calls), "first start")
    second = TurnProvider([None])
    with cast(httpx.Client, TestClient(create_app(settings, second), headers=headers(token))) as c:
        resumed = c.post(f"/v1/runs/{run1}/resume")
        assert resumed.status_code == 201
        run2 = resumed.json()["run_id"]
        wait_for(lambda: bool(second.calls), "first resume start")
    final.turns.insert(0, [TextDelta(reply), Done()])
    with cast(httpx.Client, TestClient(create_app(settings, final), headers=headers(token))) as c:
        resumed = c.post(f"/v1/runs/{run2}/resume")
        assert resumed.status_code == 201
        wait_finished(settings, str(resumed.json()["run_id"]))
        stored = c.get(f"/v1/conversations/{chat}/messages").json()
    assert [item["text"] for item in stored] == ["first", reply]
    return chat, stored


def test_editing_an_earlier_turn_cuts_a_repeated_resumes_answer(tmp_path: Path) -> None:
    """dot's audit of main d7a237a5 (msg 6848, finding 1): the resumed answer
    stayed in the transcript when an earlier owner turn was edited."""
    settings = Settings(data_dir=tmp_path)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    final = TurnProvider([[TextDelta("new reply"), Done()]])
    chat, stored = _twice_resumed_chat(settings, token, "resumed reply", final)
    with cast(httpx.Client, TestClient(create_app(settings, final), headers=headers(token))) as c:
        path = f"/v1/conversations/{chat}/messages"
        edited = c.post(f"{path}/{stored[0]['id']}/edit", json={"text": "edited"})
        assert edited.status_code == 201, edited.text
        wait_finished(settings, str(edited.json()["run_id"]))
        history = c.get(path).json()
    assert [item["text"] for item in history] == ["edited", "new reply"]
    assert [owner_text(turn) for turn in final.calls[-1][0]] == ["edited"]


def test_asking_a_repeated_resumes_answer_again_answers_its_owner(tmp_path: Path) -> None:
    """dot's audit of main d7a237a5 (msg 6848, finding 1): regenerating the
    resumed reply answered 422 "there is no message to ask again"."""
    settings = Settings(data_dir=tmp_path)
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    final = TurnProvider([[TextDelta("another reply"), Done()]])
    chat, stored = _twice_resumed_chat(settings, token, "resumed reply", final)
    with cast(httpx.Client, TestClient(create_app(settings, final), headers=headers(token))) as c:
        path = f"/v1/conversations/{chat}/messages"
        again = c.post(f"{path}/{stored[1]['id']}/regenerate")
        assert again.status_code == 201, again.text
        wait_finished(settings, str(again.json()["run_id"]))
        history = c.get(path).json()
    assert [item["text"] for item in history] == ["first", "another reply"]
    assert [owner_text(turn) for turn in final.calls[-1][0]] == ["first"]
