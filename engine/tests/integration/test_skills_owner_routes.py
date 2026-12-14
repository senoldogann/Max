"""Task 236: protect typed owner invocation and literal text across downgrade."""

import asyncio
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from maxd.api import create_app
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, initialize_database
from maxd.store.chat_queue import SkillInvocation, accept_chat_message, claim_next_chat_message
from maxd.store.db import connect
from maxd.store.skills import SkillError, SkillStore


def test_literal_slash_has_a_distinct_idempotent_route(tmp_path: Path) -> None:
    asyncio.run(_assert_literal_slash_route(tmp_path))


async def _assert_literal_slash_route(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, test_mode=True)
    app = create_app(settings, None, skills_test_harness=True)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        token = DeviceTokenStore(settings.database_path).create_device_token("owner")
        headers = {"Authorization": f"Bearer {token}", "X-Max-API": "3"}
        created = await client.post("/v1/conversations", headers=headers, json={})
        chat_id = str(created.json()["id"])
        route = f"/v1/conversations/{chat_id}/literal-messages/{uuid4().hex}"
        text = "/notes as an example"
        posted = await client.put(route, headers=headers, json={"text": text})
        assert posted.status_code == 201
        run_id = posted.json()["run_id"]
        replayed = await client.put(route, headers=headers, json={"text": text})
        assert replayed.status_code == 201 and replayed.json()["run_id"] == run_id
        history = await client.get(f"/v1/conversations/{chat_id}/messages", headers=headers)
        assert [x["text"] for x in history.json() if x["role"] == "user"] == [text]


def test_skill_admission_refuses_a_schedule_origin_before_writing(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    path = settings.database_path
    initialize_database(path)
    chats = ConversationStore(path)
    source = chats.create_conversation(None)
    scheduled = chats.create_conversation(None)
    assert accept_chat_message(path, source.id, "Review", settings.provider, None)
    source_run = claim_next_chat_message(path, source.id)
    assert source_run is not None
    store = SkillStore(path)
    proposal = store.propose(source_run.id, "notes", "Notes", "Review language.")
    skill_id = store.decide(proposal.id, proposal.digest, "approve").skill_id
    assert skill_id is not None
    with closing(connect(path)) as db, db:
        _ = db.execute(
            "INSERT INTO runs (id, conversation_id, status, created_at, schedule_id)"
            " VALUES (?, ?, 'done', ?, ?)",
            (uuid4().hex, scheduled.id, datetime.now(UTC).isoformat(), uuid4().hex),
        )
    with pytest.raises(SkillError, match="skill_unavailable"):
        accept_chat_message(
            path,
            scheduled.id,
            "Words",
            settings.provider,
            uuid4().hex,
            skill=SkillInvocation(skill_id, 1),
        )
    assert chats.list_messages(scheduled.id) == []
