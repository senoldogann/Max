"""Task 945: actual reply stream, stored usage, SSE and diagnostics agree."""

import json
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import cast

import pytest
from fastapi.testclient import TestClient

from maxd.api import create_app
from maxd.api.auth import API_VERSION
from maxd.diagnostics.current import set_sink, utc_now
from maxd.diagnostics.sink import SINK_FILE_NAME, DiagnosticsSink
from maxd.json_types import JsonObject
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, McpConnection, ProviderEvent
from maxd.providers.claude_cli.parse import ReplyStream
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore

_KEYS = ("fresh_input_tokens", "cache_creation_tokens", "cache_read_tokens", "num_turns")
_DIAGNOSTICS = ("tokens_in", "cache_creation", "cache_read", "num_turns")


class _FixtureStream:
    def __init__(self, lines: Sequence[JsonObject]) -> None:
        self.lines = lines

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        reply = ReplyStream()
        for line in self.lines:
            for event in reply.parse(json.dumps(line)):
                yield event


def _call(call_id: str, timestamp: str | None, name: str = "mcp__max__goal_list") -> JsonObject:
    return {
        "type": "assistant",
        "timestamp": timestamp,
        "message": {
            "id": call_id,
            "content": [{"type": "tool_use", "id": call_id, "name": name, "input": {}}],
        },
    }


def _run_fixture(
    tmp_path: Path, rows: list[JsonObject]
) -> tuple[list[JsonObject], list[JsonObject], JsonObject]:
    settings = Settings(data_dir=tmp_path, log_dir=tmp_path / "logs")
    app = create_app(settings, _FixtureStream(rows))
    token = DeviceTokenStore(settings.database_path).create_device_token("local test fixture")
    chat = ConversationStore(settings.database_path).create_conversation(None)
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
    set_sink(DiagnosticsSink(settings.log_dir, utc_now))
    try:
        with TestClient(app, headers=headers) as client:
            response = client.post(
                f"/v1/conversations/{chat.id}/messages", json={"text": "Offline fixture"}
            )
            assert response.status_code == 201
            run_id = cast(str, response.json()["run_id"])
            with client.stream("GET", f"/v1/runs/{run_id}/events") as events:
                assert events.status_code == 200
                sse = [
                    cast(JsonObject, json.loads(line[6:]))
                    for line in events.iter_lines()
                    if line.startswith("data: ")
                ]
    finally:
        set_sink(None)
    stored = [event.data for event in RunStore(settings.database_path).list_events(run_id, 0)]
    raw = (settings.log_dir / SINK_FILE_NAME).read_text().splitlines()
    calls = [cast(JsonObject, json.loads(line)) for line in raw]
    [diagnostic] = [
        row for row in calls if row["kind"] == "provider_call" and row["run_id"] == run_id
    ]
    return stored, sse, diagnostic


@pytest.mark.parametrize("known", [True, False])
def test_cli_result_keeps_known_and_unknown_diagnostics(tmp_path: Path, known: bool) -> None:
    """#1115 lost fields in ReplyStream and let an unmeasured call erase the gap."""
    usage: JsonObject = {
        "output_tokens": 8 if known else 4,
        "cache_read_input_tokens": 0 if known else False,
    }
    if known:
        usage.update(input_tokens=2, cache_creation_input_tokens=930)
    legacy = (932, 8) if known else (0, 4)
    breakdown = (2, 930, 0, 3) if known else (None,) * 4
    stored, sse, row = _run_fixture(
        tmp_path,
        [
            {"type": "user", "timestamp": "2026-12-16T10:00:00Z", "message": {"content": []}},
            _call("measured", "2026-12-16T10:00:01.250Z"),
            _call("unmeasured", None),
            {
                "type": "result",
                "result": "Offline fixture complete.",
                "usage": usage,
                "num_turns": 3 if known else True,
                "ttft_ms": 800,
            },
        ],
    )
    for events in (stored, sse):
        assert events[-1]["type"] == "done"
        [wire] = [event for event in events if event["type"] == "usage"]
        assert (wire["input_tokens"], wire["output_tokens"]) == legacy
        assert {key: wire[key] for key in _KEYS if key in wire} == {
            key: amount for key, amount in zip(_KEYS, breakdown, strict=True) if amount is not None
        }
    assert tuple(row[key] for key in _DIAGNOSTICS) == breakdown
    assert row["tokens_out"] == legacy[1]
    assert (row["model_gap_ms"], row["ttft_ms"]) == (1250, 800)
    assert "Offline fixture" not in json.dumps(row)


def test_child_usage_is_not_run_usage_on_failure(tmp_path: Path) -> None:
    """Task 945: a completed sub-agent may report before the whole run fails."""
    message: JsonObject = {"id": "report", "usage": {"input_tokens": 5, "output_tokens": 3}}
    answer: JsonObject = {"type": "tool_result", "tool_use_id": "child", "content": "Offline."}
    stored, sse, row = _run_fixture(
        tmp_path,
        [
            _call("child", None, "Agent"),
            {"type": "assistant", "parent_tool_use_id": "child", "message": message},
            {"type": "user", "message": {"content": [answer]}},
            {"type": "result", "is_error": True},
        ],
    )
    for events in (stored, sse):
        [usage] = [item for item in events if item["type"] == "usage"]
        assert (usage["agent"], usage["input_tokens"], usage["output_tokens"]) == (1, 5, 3)
        assert events[-1]["type"] == "error"
    assert all(row[key] is None for key in (*_DIAGNOSTICS, "tokens_out"))
