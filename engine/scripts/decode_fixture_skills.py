"""Capture Skills route replies from the explicit, inert test harness, never a daemon."""

from collections.abc import AsyncIterator
from pathlib import Path
from uuid import uuid4

from decode_fixture_routes import Capture
from decode_fixture_table import ROUTES
from fastapi.testclient import TestClient
from upgrade_client import ApiError
from upgrade_json import Json, JsonObject, as_object, parse, text

from maxd.api import create_app
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, ProviderEvent, TextDelta
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.chat_queue import accept_chat_message, claim_next_chat_message, finish_chat_message
from maxd.store.skills import SkillStore


class _FixtureReply:
    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        yield TextDelta("Fixture response.")
        yield Done()


def _proposal(settings: Settings) -> tuple[str, str]:
    """Seed an owner-run proposal; no real provider or approval external call."""
    path = settings.database_path
    chat = ConversationStore(path).create_conversation("Skills fixtures")
    accepted = accept_chat_message(path, chat.id, "Fixture proposal", settings.provider, None)
    run = claim_next_chat_message(path, chat.id)
    if run is None or run.id != accepted:
        raise ApiError("the Skills fixture could not claim its seeded run")
    proposal = SkillStore(path).propose(run.id, "fixture-notes", "Notes", "Use short bullets.")
    if not finish_chat_message(path, run, Done(), "Fixture response."):
        raise ApiError("the Skills fixture could not end its seeded run")
    return chat.id, proposal.id


def capture_skills(data_dir: Path, capture: Capture) -> None:
    settings = Settings(data_dir=data_dir, test_mode=True)
    app = create_app(settings, _FixtureReply(), skills_test_harness=True)
    with TestClient(app) as client:
        token = DeviceTokenStore(settings.database_path).create_device_token("Fixture owner")
        client.headers.update({"Authorization": f"Bearer {token}", "X-Max-API": "3"})
        chat_id, proposal_id = _proposal(settings)

        def call(
            name: str, path: str, body: JsonObject | None = None, *, status: int = 200
        ) -> Json:
            route = next(row for row in ROUTES if row.name == name and row.pilot_only)
            response = client.request(route.method, path, json=body)
            if response.status_code != status:
                raise ApiError(f"{name} returned {response.status_code}, expected {status}")
            return capture.record(route, status, parse(response.text) if status != 204 else None)

        proposal_path = f"/v1/skill-proposals/{proposal_id}"
        read = as_object(call("skill-proposal-read", proposal_path))
        accepted = as_object(
            call(
                "skill-proposal-decision",
                f"{proposal_path}/decision",
                {"digest": text(read, "digest"), "decision": "approve"},
            )
        )
        skill_id = text(accepted, "skill_id")
        skill_path = f"/v1/skills/{skill_id}"
        call("skills-catalog", "/v1/skills")
        call("skill-read", skill_path)
        call(
            "skill-edit",
            skill_path,
            {"revision": 1, "title": "Notes edited", "instructions": "Use two bullets."},
        )
        chat = f"/v1/conversations/{chat_id}"
        call(
            "skill-literal-message",
            f"{chat}/literal-messages/{uuid4()}",
            {"text": "/not-an-invocation"},
            status=201,
        )
        call(
            "skill-invocation",
            f"{chat}/skill-invocations/{uuid4()}",
            {"skill_id": skill_id, "revision": 2, "text": "Fixture input"},
            status=201,
        )
        call("skill-delete", f"{skill_path}?revision=2", status=204)
