"""Scripted provider: replay, gating, and malformed scripts (task 91)."""

import asyncio
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval
from maxd.model_choice import CLI_DEFAULT
from maxd.providers.base import (
    Done,
    Error,
    McpConnection,
    ProviderEvent,
    TextDelta,
    ToolCall,
    Usage,
)
from maxd.providers.scripted import ScriptedProvider, ScriptError, load_script
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.waits import HANG_GUARD_SECONDS

_APPROVAL_SCRIPT: dict[str, object] = {
    "turns": [
        [
            {
                "type": "approval",
                "label": "Send reply",
                "allowed_text": "sent",
                "denied_text": "not sent",
            }
        ]
    ]
}


@dataclass(frozen=True, slots=True)
class _Fixture:
    provider: ScriptedProvider
    broker: ApprovalBroker
    approvals: ApprovalStore
    tokens: RunTokens


def _fixture(tmp_path: Path, script: object, approval_timeout_seconds: float = 600.0) -> _Fixture:
    path = tmp_path / "script.json"
    path.write_text(json.dumps(script), encoding="utf-8")
    tokens = RunTokens()
    approvals = ApprovalStore(tmp_path / "maxd.sqlite3")
    broker = ApprovalBroker(approvals, approval_timeout_seconds)
    provider = ScriptedProvider(
        load_script(path),
        ApprovalGate(broker, tokens, PolicyStore(tmp_path / "maxd.sqlite3")),
        tokens,
    )
    return _Fixture(provider, broker, approvals, tokens)


def _provider(tmp_path: Path, script: object) -> ScriptedProvider:
    return _fixture(tmp_path, script).provider


def _collect(provider: ScriptedProvider, mcp: McpConnection | None = None) -> list[ProviderEvent]:
    async def run() -> list[ProviderEvent]:
        return [event async for event in provider.stream([], "", mcp, CLI_DEFAULT)]

    return asyncio.run(run())


def test_replays_turns_in_order_then_errors(tmp_path: Path) -> None:
    provider = _provider(
        tmp_path,
        {
            "turns": [
                [
                    {"type": "text", "text": "Merhaba"},
                    {"type": "tool_call", "id": "1", "name": "fixture", "arguments": {"a": 1}},
                    {"type": "usage", "input_tokens": 3, "output_tokens": 2},
                ],
                [{"type": "error", "code": "transient", "message": "boom"}],
            ]
        },
    )
    assert _collect(provider) == [
        TextDelta("Merhaba"),
        ToolCall("1", "fixture", '{"a": 1}'),
        Usage(3, 2),
        Done(),
    ]
    assert _collect(provider) == [Error("transient", "boom")]
    assert _collect(provider) == [Error("malformed", "scripted provider ran out of turns")]


@pytest.mark.parametrize(
    "mcp",
    [None, McpConnection("http://127.0.0.1:8771/mcp", "not-a-run-token", web_search=False)],
    ids=["no-mcp", "unknown-token"],
)
def test_approval_without_a_run_is_an_error(tmp_path: Path, mcp: McpConnection | None) -> None:
    provider = _provider(tmp_path, _APPROVAL_SCRIPT)
    assert _collect(provider, mcp) == [Error("malformed", "approval step needs a run token")]


async def _wait_pending(approvals: ApprovalStore) -> Approval:
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while True:
            pending = approvals.list(["pending"], 10)
            if pending:
                return pending[0]
            await asyncio.sleep(0.01)


async def _approval_turn(tmp_path: Path, allow: bool | None) -> list[ProviderEvent]:
    """One approval step through the real gate and broker on a tmp store.

    ``allow`` decides via the broker; ``None`` lets a short approval timeout
    expire instead.
    """
    timeout = 0.1 if allow is None else 600.0
    fixture = _fixture(tmp_path, _APPROVAL_SCRIPT, approval_timeout_seconds=timeout)
    database = tmp_path / "maxd.sqlite3"
    conversations = ConversationStore(database)
    chat = conversations.create_conversation("e2e")
    assert conversations.update_conversation(chat.id, None, "ask_risky") is not None
    run = enqueue(database, MessageRun(chat.id, "Send reply", "scripted", "ask_risky", None))
    assert run is not None
    devices = DeviceTokenStore(database)
    device_id = devices.device_id(devices.create_device_token("fixture phone"))
    assert device_id is not None
    token = fixture.tokens.mint(
        RunContext(
            run.id,
            "ask_risky",
            None,
            run.conversation_id,
            ConversationTaint(False),
            start_rule=run.start_rule,
        )
    )
    mcp = McpConnection("http://127.0.0.1:8771/mcp", token, web_search=False)

    async def collect() -> list[ProviderEvent]:
        return [event async for event in fixture.provider.stream([], "", mcp, CLI_DEFAULT)]

    turn = asyncio.create_task(collect())
    if allow is not None:
        pending = await _wait_pending(fixture.approvals)
        assert pending.run_id == run.id
        decided = fixture.broker.decide(pending.id, allow, device_id, None)
        assert decided is not None
        assert decided.status == ("allowed" if allow else "denied")
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        return await turn


@pytest.mark.parametrize(
    ("allow", "expected"),
    [(True, "sent"), (False, "not sent"), (None, "not sent")],
    ids=["owner-allows", "owner-denies", "approval-expires"],
)
def test_approval_step_through_real_gate(tmp_path: Path, allow: bool | None, expected: str) -> None:
    assert asyncio.run(_approval_turn(tmp_path, allow)) == [TextDelta(expected), Done()]


@pytest.mark.parametrize(
    "script",
    [
        {},
        {"turns": []},
        {"turns": [[{"type": "nope"}]]},
        {"turns": [[{"type": "text"}]]},
        {"turns": [[{"type": "wait", "milliseconds": -1}]]},
        {"turns": [[{"type": "error", "code": "nope", "message": "x"}]]},
    ],
)
def test_malformed_scripts_are_refused(tmp_path: Path, script: object) -> None:
    path = tmp_path / "script.json"
    path.write_text(json.dumps(script), encoding="utf-8")
    with pytest.raises(ScriptError):
        load_script(path)


def test_scripted_provider_needs_test_mode_and_a_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="MAX_TEST_MODE"):
        Settings.from_env({"MAX_PROVIDER": "scripted"})
    with pytest.raises(ValueError, match="MAX_SCRIPTED_PROVIDER_FILE"):
        Settings.from_env({"MAX_PROVIDER": "scripted", "MAX_TEST_MODE": "1"})
    settings = Settings.from_env(
        {
            "MAX_PROVIDER": "scripted",
            "MAX_TEST_MODE": "1",
            "MAX_SCRIPTED_PROVIDER_FILE": str(tmp_path / "s.json"),
            "MAX_APPROVAL_TIMEOUT_SECONDS": "2",
        }
    )
    assert settings.provider == "scripted"
    assert settings.approval_timeout_seconds == 2.0
    with pytest.raises(ValueError, match="MAX_TEST_MODE"):
        Settings.from_env({"MAX_APPROVAL_TIMEOUT_SECONDS": "2"})
