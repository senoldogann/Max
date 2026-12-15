"""The Task 236 capability does not expose a production prototype."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import httpx

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.propose_skill import ProposeSkill
from maxd.api import create_app
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore, initialize_database
from maxd.store.chat_queue import (
    SkillInvocation,
    accept_chat_message,
    claim_next_chat_message,
    finish_chat_message,
)
from maxd.store.skills import SkillStore
from support.turns import owner_text
from support.waits import HANG_GUARD_SECONDS


def _headers(settings: Settings) -> dict[str, str]:
    token = DeviceTokenStore(settings.database_path).create_device_token("owner")
    return {"Authorization": f"Bearer {token}", "X-Max-API": "3"}


def test_skill_catalog_is_device_authenticated_in_test_mode(tmp_path: Path) -> None:
    asyncio.run(_assert_skills_discovery(tmp_path, True))


def test_skill_catalog_is_not_enabled_on_production(tmp_path: Path) -> None:
    asyncio.run(_assert_skills_discovery(tmp_path, False))


async def _assert_skills_discovery(tmp_path: Path, test_mode: bool) -> None:
    settings = Settings(data_dir=tmp_path, test_mode=test_mode)
    app = create_app(settings, None, skills_test_harness=test_mode)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        headers = _headers(settings)
        version = (await client.get("/v1/version", headers=headers)).json()
        catalog = await client.get("/v1/skills", headers=headers)
        if test_mode:
            assert (await client.get("/v1/skills")).status_code == 401
            assert "skills" in version["features"]
            assert catalog.status_code == 200 and catalog.json() == []
        else:
            assert "skills" not in version.get("features", [])
            assert catalog.status_code == 404


def test_saved_skill_replays_by_uuid_and_never_uses_an_edited_revision(tmp_path: Path) -> None:
    asyncio.run(_exercise_skill_replay(tmp_path))


class _HeldProvider:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.seen: list[list[str]] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        received = [owner_text(message) for message in messages]
        self.seen.append(received)
        if received[-1] == "Hold":
            self.started.set()
            await self.release.wait()
        yield TextDelta("done")
        yield Done()


async def _exercise_skill_replay(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, test_mode=True)
    provider = _HeldProvider()
    app = create_app(settings, provider, skills_test_harness=True)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        headers = _headers(settings)
        created = await client.post("/v1/conversations", headers=headers, json={})
        chat_id = str(created.json()["id"])
        chat = f"/v1/conversations/{chat_id}"
        first = await client.post(f"{chat}/messages", headers=headers, json={"text": "Hold"})
        assert first.status_code == 201
        await asyncio.wait_for(provider.started.wait(), HANG_GUARD_SECONDS)

        first_run = str(first.json()["run_id"])
        store = SkillStore(settings.database_path)

        registry = ProposeSkill.from_store(
            store, eligible=lambda run: run.run_id == first_run
        ).registry()
        result = await registry.call(
            RunContext(first_run, "full_auto", None, chat_id, ConversationTaint(False)),
            "skill_propose",
            {"slug": "notes", "title": "Notes", "instructions": "Organize short meeting notes."},
        )
        assert not result.is_error
        transcript = await client.get(f"{chat}/messages", headers=headers)
        reference = transcript.json()[0]["skill_proposal"]
        assert set(reference) == {"proposal_id"}
        proposal_id = str(reference["proposal_id"])
        pre = await client.get("/v1/skills", headers=headers)
        assert pre.json() == []
        read = await client.get(f"/v1/skill-proposals/{proposal_id}", headers=headers)
        devices = DeviceTokenStore(settings.database_path)
        revoked_token = devices.create_device_token("Removed device")
        revoked = devices.lookup(revoked_token)
        assert revoked is not None
        assert devices.revoke(revoked, revoked.id, datetime.now(UTC)) == "revoked"
        denied = await client.put(
            f"/v1/skill-proposals/{proposal_id}/decision",
            headers={"Authorization": f"Bearer {revoked_token}", "X-Max-API": "3"},
            json={"digest": read.json()["digest"], "decision": "approve"},
        )
        assert denied.status_code == 401
        assert (await client.get("/v1/skills", headers=headers)).json() == []
        assert read.json()["instructions"] == "Organize short meeting notes."
        outcome = await client.put(
            f"/v1/skill-proposals/{proposal_id}/decision",
            headers=headers,
            json={"digest": read.json()["digest"], "decision": "approve"},
        )
        assert outcome.status_code == 200
        skill_id = str(outcome.json()["skill_id"])
        catalog = await client.get("/v1/skills", headers=headers)
        assert catalog.json() == [
            {"id": skill_id, "slug": "notes", "revision": 1, "title": "Notes"}
        ]

        identity = uuid4().hex
        invoke = f"{chat}/skill-invocations/{identity}"
        body = {"skill_id": skill_id, "revision": 1, "text": "Include two headings."}
        posted = await client.put(invoke, headers=headers, json=body)
        assert posted.status_code == 201
        queued_id = str(posted.json()["run_id"])
        assert posted.json()["run_state"] == "queued"
        update = await client.patch(
            f"/v1/skills/{skill_id}",
            headers=headers,
            json={"revision": 1, "title": "Notes", "instructions": "New revision."},
        )
        assert update.status_code == 200
        replay = await client.put(invoke, headers=headers, json=body)
        assert replay.status_code == 201
        assert replay.json()["run_id"] == queued_id
        stale = await client.put(
            f"{chat}/skill-invocations/{uuid4().hex}", headers=headers, json=body
        )
        assert stale.status_code == 409
        conflict = await client.put(
            f"{chat}/messages/{identity}",
            headers=headers,
            json={"text": "/notes Include two headings."},
        )
        assert conflict.status_code == 409

        provider.release.set()
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            response = await client.get(f"/v1/runs/{queued_id}/events", headers=headers)
        assert response.status_code == 200
        assert len(provider.seen) == 2
        assert "Organize short meeting notes." in provider.seen[-1][-1]
        assert "Include two headings." in provider.seen[-1][-1]
        assert "New revision." not in provider.seen[-1][-1]
        assert not provider.seen[-1][-1].startswith("/")

        history = await client.get(f"{chat}/messages", headers=headers)
        assert "/notes Include two headings." in [message["text"] for message in history.json()]
        third = await client.post(f"{chat}/messages", headers=headers, json={"text": "Next"})
        assert third.status_code == 201
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            response = await client.get(
                f"/v1/runs/{third.json()['run_id']}/events", headers=headers
            )
        assert response.status_code == 200
        assert provider.seen[-1][-1] == "Next"
        assert not any("Organize short meeting notes." in text for text in provider.seen[-1])

        # The persisted terminal event can arrive before the launcher's
        # completion callback. Let that callback finish its legitimate wake
        # before testing the separate, replay-only admission.
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while app.state.run_tasks:
                await asyncio.sleep(0)
        # A retry cannot wake unrelated work held between owner sends.
        waiting = accept_chat_message(
            settings.database_path, chat_id, "Held unrelated draft", settings.provider, None
        )
        assert waiting is not None
        again = await client.put(invoke, headers=headers, json=body)
        assert again.json()["run_id"] == queued_id
        unrelated = RunStore(settings.database_path).get_run(waiting)
        assert unrelated is not None and unrelated.status == "queued"


def test_restart_dispatches_the_durable_skill_revision(tmp_path: Path) -> None:
    asyncio.run(_restart_queued_skill(tmp_path))


async def _restart_queued_skill(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, test_mode=True)
    path = settings.database_path
    initialize_database(path)
    chat = ConversationStore(path).create_conversation(None)
    source = accept_chat_message(path, chat.id, "Review notes", settings.provider, None)
    assert source is not None
    run = claim_next_chat_message(path, chat.id)
    assert run is not None and run.id == source
    store = SkillStore(path)
    proposal = store.propose(run.id, "notes", "Notes", "Use the reviewed structure.")
    skill_id = store.decide(proposal.id, proposal.digest, "approve").skill_id
    assert skill_id is not None
    assert finish_chat_message(path, run, Done(), "")
    queued = accept_chat_message(
        path,
        chat.id,
        "Keep this short.",
        settings.provider,
        uuid4().hex,
        skill=SkillInvocation(skill_id, 1),
    )
    assert queued is not None
    store.edit(skill_id, 1, "Notes", "A later edit must not change this run.")

    # The fresh app opens the same DB and resumes the accepted message on startup.
    provider = _HeldProvider()
    app = create_app(settings, provider, skills_test_harness=True)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            response = await client.get(f"/v1/runs/{queued}/events", headers=_headers(settings))
        assert response.status_code == 200
        assert len(provider.seen) == 1
        assert "Use the reviewed structure." in provider.seen[0][-1]
        assert "Keep this short." in provider.seen[0][-1]
        assert "A later edit" not in provider.seen[0][-1]


def test_test_mode_environment_alone_does_not_activate_skills(tmp_path: Path) -> None:
    asyncio.run(_assert_skills_stay_dark(tmp_path))


async def _assert_skills_stay_dark(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, test_mode=True)
    app = create_app(settings, None)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        headers = _headers(settings)
        version = (await client.get("/v1/version", headers=headers)).json()
        assert "skills" not in version.get("features", [])
        assert (await client.get("/v1/skills", headers=headers)).status_code == 404
