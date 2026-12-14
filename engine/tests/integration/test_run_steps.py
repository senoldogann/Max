"""The Activity detail reads an allowlisted snapshot, not an SSE replay."""

from pathlib import Path
from typing import TypedDict, cast

import httpx
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.approvals.types import ApprovalRequest
from maxd.json_types import JsonObject
from maxd.providers.base import Done, Error, TextDelta, ToolCall
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.approvals import ApprovalStore
from support.api_compat import NEW_APP, classify
from support.push_fixture import FinishingProvider


class _StepWire(TypedDict):
    id: int
    kind: str
    time: str


class _StepsWire(TypedDict):
    state: str
    steps: list[_StepWire]
    truncated: bool


def _client(tmp_path: Path) -> tuple[Settings, httpx.Client]:
    settings = Settings(data_dir=tmp_path)
    token = DeviceTokenStore(settings.database_path).create_device_token("fixture")
    return settings, cast(
        httpx.Client,
        TestClient(
            create_app(settings, FinishingProvider(Done())),
            headers={"X-Max-API": "3", "Authorization": f"Bearer {token}"},
        ),
    )


def test_steps_are_scoped_ordered_and_do_not_return_tool_arguments(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        chats = ConversationStore(settings.database_path)
        runs = RunStore(settings.database_path)
        run = runs.create_run(chats.create_conversation(None).id)
        other = runs.create_run(chats.create_conversation(None).id)
        path = f"/v1/runs/{run.id}/steps"
        first = runs.append_event(
            run.id, ToolCall("opaque-id", "browser_navigate", '{"url":"https://private.example"}')
        )
        runs.append_event(run.id, TextDelta("private reply"))
        runs.append_event(run.id, ToolCall("private-tool", "unlisted_tool", '{"key":"private"}'))
        second = runs.append_event(
            run.id, ToolCall("opaque-memory-id", "memory_recall", '{"query":"private question"}')
        )
        runs.append_event(other.id, ToolCall("other-id", "desktop_act"))

        response = client.get(path)
        assert response.status_code == 200
        body = cast(_StepsWire, response.json())
        assert body["state"] == "running"
        assert not body["truncated"]
        assert [(step["id"], step["kind"]) for step in body["steps"]] == [
            (first, "browser_navigation"),
            (second, "memory_search"),
        ]
        assert all(set(step) == {"id", "kind", "time"} for step in body["steps"])
        assert "private" not in response.text and "opaque" not in response.text
        assert client.get("/v1/runs/missing/steps").status_code == 404

        client.headers.pop("Authorization")
        assert client.get(path).status_code == 401


def test_steps_distinguish_empty_terminal_and_truncated_runs(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        chats = ConversationStore(settings.database_path)
        runs = RunStore(settings.database_path)
        run = runs.create_run(chats.create_conversation(None).id)
        path = f"/v1/runs/{run.id}/steps"
        assert client.get(path).json() == {"state": "running", "steps": [], "truncated": False}
        assert runs.finish_existing_run(run, Done(), "")
        assert client.get(path).json() == {"state": "finished", "steps": [], "truncated": False}

        run = runs.create_run(chats.create_conversation(None).id)
        ids = [runs.append_event(run.id, ToolCall(str(i), "memory_append")) for i in range(201)]
        assert runs.try_end_run(run.id, Error("interrupted", "do not show this raw diagnostic"))
        response = client.get(f"/v1/runs/{run.id}/steps")
        body = cast(_StepsWire, response.json())
        assert body["state"] == "interrupted"
        assert body["truncated"]
        assert [step["id"] for step in body["steps"]] == ids[-200:]
        assert {step["kind"] for step in body["steps"]} == {"memory_edit"}
        assert "raw diagnostic" not in response.text


def test_steps_show_approval_milestones_without_protected_payloads(tmp_path: Path) -> None:
    settings, client = _client(tmp_path)
    with client:
        chats = ConversationStore(settings.database_path)
        runs = RunStore(settings.database_path)
        approvals = ApprovalStore(settings.database_path)
        run = runs.create_run(chats.create_conversation(None).id)
        approval = approvals.open(
            ApprovalRequest(
                run.id,
                "browser_act",
                "web_browsing",
                "private approval summary",
                {"text": "never return this"},
                categories=("web_browsing",),
            )
        )
        assert approval is not None
        path = f"/v1/runs/{run.id}/steps"
        response = client.get(path)
        assert response.status_code == 200
        body = cast(_StepsWire, response.json())
        assert body["state"] == "waiting"
        assert [step["kind"] for step in body["steps"]] == ["approval_requested"]
        assert approval.id not in response.text and "private approval summary" not in response.text
        approvals.expire(approval.id)
        response = client.get(path)
        assert response.status_code == 200
        body = cast(_StepsWire, response.json())
        assert body["state"] == "running"
        assert [step["kind"] for step in body["steps"]] == [
            "approval_requested",
            "approval_resolved",
        ]

        assert client.get(path, headers={"X-Max-API": "2"}).status_code == 426


def test_only_the_marked_activity_read_is_compatible_with_older_engines() -> None:
    base: JsonObject = {"paths": {}}
    activity_path = "/v1/runs/{run_id}/steps"
    paths: JsonObject = {activity_path: {"get": {"x-max-optional": True}}}
    head: JsonObject = {"paths": paths}
    assert [item.verdict for item in classify(base, head, frozenset())] == [
        "compatible",
        "compatible",
    ]
    paths["/v1/unrelated"] = {"get": {"x-max-optional": True}}
    paths[activity_path] = {"get": {}}
    breaking = [
        item.detail
        for item in classify(base, head, frozenset())
        if item.pair == NEW_APP and item.verdict == "breaking"
    ]
    assert set(breaking) == {
        "GET /v1/unrelated: route added",
        f"GET {activity_path}: route added",
    }
