"""Reply-to fixes from the recheck of PR #569 (task 641).

A reply steered into a running run must reach the model with its quote, and
a quote names only what the owner typed as the owner's words.
"""

import asyncio
from contextlib import closing
from pathlib import Path
from typing import cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.chat_history import chat_history
from maxd.reply_to import ReplyTarget
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, connect
from maxd.store.chat_queue import accept_chat_message, accept_new_chat, claim_next_chat_message
from support.steering_server import SteeringProvider, echo, steering_client
from support.waits import HANG_GUARD_SECONDS

_QUESTION = "Shall I book the 9:40 train or the 11:15 one?"


def test_a_reply_steered_into_a_running_run_reaches_the_model_with_its_quote(
    tmp_path: Path,
) -> None:
    """Found by the recheck of PR #569: a reply sent while a run was working
    was steered into it as its raw words only, so the model saw "the later
    one" with no quote and could not tell what it answered."""
    asyncio.run(_steered_reply(tmp_path))


async def _steered_reply(tmp_path: Path) -> None:
    provider = SteeringProvider(parallel=False)
    async with steering_client(tmp_path, provider, echo) as client:
        database = Settings(data_dir=tmp_path).database_path
        created = await client.post("/v1/conversations", json={})
        chat_id = str(created.json()["id"])
        asked = ConversationStore(database).add_message(chat_id, "assistant", _QUESTION)
        path = f"/v1/conversations/{chat_id}/messages"
        first = await client.post(path, json={"text": "also check the weather"})
        await asyncio.wait_for(provider.started.wait(), HANG_GUARD_SECONDS)
        reply = await client.post(
            path, json={"text": "the later one", "reply_to": {"message_id": asked.id}}
        )
        assert reply.json()["run_state"] == "queued"
        provider.call_tool.set()
        events = await client.get(f"/v1/runs/{first.json()['run_id']}/events")
        assert "event: done" in events.text

    note = provider.tool_texts[0][1]
    fenced = note[note.index("<owner_message>\n") : note.index("\n</owner_message>")]
    assert "[The owner is replying to this earlier message from you (Max).]" in fenced
    assert '<quoted_message nonce="' in fenced and 'author="max">' in fenced
    assert _QUESTION in fenced
    assert fenced.endswith('</quoted_message nonce="' + _nonce(fenced) + '">\n\nthe later one')


def _nonce(fenced: str) -> str:
    start = fenced.index('nonce="') + len('nonce="')
    return fenced[start : fenced.index('"', start)]


def _client(settings: Settings) -> httpx.Client:
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": "3", "Authorization": f"Bearer {token}"}
    return cast(httpx.Client, TestClient(create_app(settings, None), headers=headers))


def test_a_reply_to_an_accepted_ideas_prompt_never_quotes_it_as_the_owner(
    tmp_path: Path,
) -> None:
    """Found by the recheck of PR #569: ``author_of`` called every ``user``
    row without a kind the owner's, so an accepted idea's prompt, which Max
    wrote, was quoted as the owner's own words."""
    settings = Settings(data_dir=tmp_path)
    path = settings.database_path
    ConversationStore(path).initialize()
    chat_id, idea_run = accept_new_chat(path, "Plan the week", "Plan my week.", "fake")
    prompt = ConversationStore(path).list_messages(chat_id)[0]
    assert prompt.run_id == idea_run
    started = claim_next_chat_message(path, chat_id)
    assert started is not None and started.id == idea_run
    with closing(connect(path)) as db, db:
        db.execute("UPDATE runs SET status = 'done' WHERE id = ?", (idea_run,))
    target = ReplyTarget(prompt.id)
    reply_run = accept_chat_message(path, chat_id, "less on Friday", "fake", None, reply_to=target)
    claimed = claim_next_chat_message(path, chat_id)
    assert claimed is not None and claimed.id == reply_run
    current = chat_history(path, settings.attachments_dir, chat_id, claimed.id)[-1].text
    assert current.splitlines()[0] == (
        "[The owner is replying to this earlier message from an accepted idea's prompt.]"
    )
    assert 'author="idea"' in current and 'author="owner"' not in current
    with _client(settings) as client:
        messages = client.get(f"/v1/conversations/{chat_id}/messages").json()
    assert messages[-1]["reply_to"]["author"] == "idea"
