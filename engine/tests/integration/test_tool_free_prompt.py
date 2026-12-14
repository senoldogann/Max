"""A run without tool access is never told to use tools (task 204).

Task 374 made OpenCode Go chats standalone public reads, so they no longer
take the owner prompt at all; this pins the owner-prompt path a tool-less
Claude run takes, which the red PR #381 suite showed still pointed at Go.
"""

import asyncio
import re
from collections.abc import AsyncIterator
from pathlib import Path

from maxd.agent.prompt import TOOL_FREE_BASE_PROMPT
from maxd.agent.run_tokens import RunTokens
from maxd.api.run_launch import RunLauncher, RunToolAccess
from maxd.api.run_limits import RUN_LIMITS
from maxd.approvals.broker import ApprovalBroker
from maxd.desktop.keep_awake import disabled_keep_awake
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent
from maxd.schedules.scheduler import SystemClock
from maxd.settings import Settings
from maxd.store import ConversationStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.waits import HANG_GUARD_SECONDS


def _desktop_ready() -> None:
    return None


class _Recorder:
    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.prompts.append(system_prompt)
        yield Done()


def _chat_prompt(tmp_path: Path, access: RunToolAccess | None) -> str:
    settings = Settings(data_dir=tmp_path)
    MemoryFiles(settings.data_dir, DEFAULT_TEMPLATES_DIR).ensure_seeded()
    RunStore(settings.database_path).initialize()
    provider = _Recorder()

    async def scenario() -> None:
        broker = ApprovalBroker(ApprovalStore(settings.database_path), 60)
        launcher = RunLauncher(
            settings,
            provider,
            _desktop_ready,
            access,
            broker,
            RUN_LIMITS,
            SystemClock().now,
            None,
            disabled_keep_awake(),
        )
        chat = ConversationStore(settings.database_path).create_conversation("chat")
        assert launcher.interactive(chat.id, "Remember that I like tea.", None, ()) is not None
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while not provider.prompts or launcher.tasks:
                await asyncio.sleep(0.01)
        await launcher.close()

    asyncio.run(scenario())
    assert len(provider.prompts) == 1
    return provider.prompts[0]


def test_a_run_without_tools_gets_the_tool_free_prompt(tmp_path: Path) -> None:
    prompt = _chat_prompt(tmp_path, None)
    assert prompt.startswith(TOOL_FREE_BASE_PROMPT.rstrip())
    assert "memory_append" not in prompt
    assert "browser_check" not in prompt
    assert "<soul revision=" in prompt and "<memory revision=" in prompt
    # It gets the owner's day and zone too, but no per-minute text.
    assert "<context>\nToday: " in prompt and "\nTime zone: " in prompt
    assert re.search(r"\[Current time: \d\d:\d\d\]", prompt) is None
    assert prompt.rstrip().endswith("</context>")


def test_a_run_with_tools_keeps_the_tool_instructions(tmp_path: Path) -> None:
    access = RunToolAccess(
        "http://127.0.0.1:1/mcp",
        RunTokens(),
        web_search=False,
        policy=PolicyStore(tmp_path / "maxd.sqlite3"),
    )
    prompt = _chat_prompt(tmp_path, access)
    assert "memory_append" in prompt
    assert "WebSearch" in prompt
