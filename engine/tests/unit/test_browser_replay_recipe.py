"""Browser playback persists a narrow same-origin recipe, not raw input (Task 550)."""

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from pydantic import ValidationError

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.api.run_execute import RunPlan, keep_event
from maxd.api.run_stream import stream_run
from maxd.browser.replay_recipe import ReplayAddress, ReplayBatch, ReplayRecipe, ReplayStep
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    ProviderEvent,
    ProviderPrompt,
    ToolCall,
    ToolResult,
)
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore

_TARGET = "a" * 64


def test_recipe_requires_one_origin_and_an_unambiguous_named_target() -> None:
    address = ReplayAddress.from_url("https://example.test:8443/contact")
    assert address is not None
    assert address.url == "https://example.test:8443/contact"
    assert address != ReplayAddress.from_url("https://example.test/contact")
    assert address != ReplayAddress.from_url("http://example.test:8443/contact")
    with pytest.raises(ValidationError):
        ReplayRecipe(
            batches=(
                ReplayBatch(
                    before=address,
                    after=ReplayAddress(origin="https://else.test", path="/"),
                    steps=(ReplayStep.model_validate({"action": "click", "target": _TARGET}),),
                ),
            )
        )


@pytest.mark.parametrize("suffix", ["?token=something", "#digest", "/../admin", "/%2e%2e/admin"])
def test_query_fragment_or_normalized_path_is_not_recorded(suffix: str) -> None:
    assert ReplayAddress.from_url("https://example.test/contact" + suffix) is None


def test_rejects_raw_input_selector_or_ref() -> None:
    for extras in ({"text": "never keep this"}, {"ref": "e1"}, {"selector": "#pay"}):
        with pytest.raises(ValidationError):
            ReplayStep.model_validate({"action": "click", "target": _TARGET, **extras})


def test_journal_keeps_replay_action_but_not_its_runtime_values() -> None:
    replay = ToolCall("local-fixture", "browser_action_run", '{"values":{"field":"hello"}}')
    assert keep_event(replay) == ToolCall("local-fixture", "browser_action_run")


class _ReplayProvider:
    """One replay call carrying a field value, then its result."""

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        del messages, system_prompt, mcp, choice
        yield ToolCall("t1", "browser_action_run", '{"values":{"field":"never keep this"}}')
        yield ToolResult("t1", "replayed")
        yield Done()


def test_the_tool_digest_keeps_replay_values_out_too(tmp_path: Path) -> None:
    """Task 338 merge: the digest records the kept call, like the journal."""
    settings = Settings(data_dir=tmp_path)
    conversation = ConversationStore(settings.database_path).create_conversation("replay")
    record = RunStore(settings.database_path).create_run(conversation.id)
    run = RunContext(
        record.id, "ask_risky", None, record.require_conversation_id(), ConversationTaint(False)
    )
    plan = RunPlan(
        prompt=lambda: ProviderPrompt([ChatMessage("user", "Replay it")], "system"),
        access=None,
        keep=keep_event,
        choice=settings.claude_choice,
        keep_tool_digest=True,
    )
    outcome = asyncio.run(stream_run(settings, _ReplayProvider(), run, plan, None))

    assert outcome.digest is not None
    assert "browser_action_run" in outcome.digest
    assert "never keep this" not in outcome.digest
