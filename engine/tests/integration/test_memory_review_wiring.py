"""Task 546 final wiring: committed writes start keyed review passes.

The app factory wires ``MemoryReview`` on both writers (chat tools and
owner saves) and dispatches through the launcher's ``memory_review``
entry: a conversation-less run, tool-free, and no tidy conversation.
Ask skips the pass entirely. The old tidy endpoint stays mounted but
unreachable until the removal slices.
"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
from fastapi import FastAPI

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.memory import MemoryTools, consolidation_registry
from maxd.api.app import MemoryMaintenance, create_app_with_maintenance
from maxd.api.auth import API_VERSION
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.memory import DEFAULT_TEMPLATES_DIR, MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.consolidation import BACKUP_DIR_NAME, COOLDOWN, MemoryConsolidation
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("owner-chat", "full_auto", None, "fixture-chat", ConversationTaint(False))
_OVER = "# Memory\n\n## About you\n\n- " + "x" * (MEMORY_BUDGET_BYTES + 100) + "\n"


class _ReviewProvider:
    """Answers the review pass with no ops; records how it was called."""

    def __init__(self) -> None:
        self.connections: list[McpConnection | None] = []
        self.started = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.connections.append(mcp)
        self.started.set()
        yield TextDelta('{"ops": []}')
        yield Done()


class _Setup:
    def __init__(self, tmp_path: Path, provider: _ReviewProvider) -> None:
        self.settings = Settings(data_dir=tmp_path)
        self.files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        self.memory = MemoryTools(
            self.files, FullAutoGate(), tmp_path / BACKUP_DIR_NAME, tmp_path / "maxd.sqlite3"
        )
        browser = BrowserService(
            BrowserConfig.from_settings(self.settings), None, HANDOFF_KEEP_SECONDS
        )
        mcp = LocalMcp(browser, self.memory.registry(), RunTokens())
        policy = PolicyStore(self.settings.database_path)
        self.policy = policy
        consolidation = MemoryConsolidation(
            tmp_path, self.files, policy, COOLDOWN, self.memory.writer
        )
        broker = ApprovalBroker(
            ApprovalStore(self.settings.database_path), APPROVAL_TIMEOUT_SECONDS
        )
        tidy_tokens = RunTokens()
        tidy = LocalMcp(
            browser,
            consolidation_registry(consolidation, ApprovalGate(broker, tidy_tokens, policy)),
            tidy_tokens,
        )
        # Built on the loop, like the daemon: startup recheck attaches.
        self.app: FastAPI = create_app_with_maintenance(
            self.settings,
            provider,
            mcp,
            broker,
            MemoryMaintenance(consolidation, tidy, self.memory.writer),
        )

    async def settle(self) -> None:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            while self.app.state.run_tasks:
                await asyncio.gather(*list(self.app.state.run_tasks), return_exceptions=True)
                await asyncio.sleep(0)

    def review_runs(self) -> list[str]:
        with sqlite3.connect(self.settings.database_path) as db:
            rows = db.execute(
                "SELECT kind || ':' || status || ':' || COALESCE(conversation_id, 'none')"
                " FROM runs ORDER BY rowid"
            ).fetchall()
        return [row[0] for row in rows]


def test_owner_save_over_budget_starts_a_review_not_a_tidy(tmp_path: Path) -> None:
    async def scenario() -> None:
        provider = _ReviewProvider()
        setup = _Setup(tmp_path, provider)
        token = DeviceTokenStore(setup.settings.database_path).create_device_token("phone")
        headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=setup.app), base_url="http://max"
        ) as client:
            before = await client.get("/v1/memory/memory", headers=headers)
            assert before.status_code == 200
            saved = await client.put(
                "/v1/memory/memory",
                headers=headers,
                json={"content": _OVER, "base_sha256": before.json()["sha256"]},
            )
            assert saved.status_code == 200
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await provider.started.wait()
            await setup.settle()
            listed = await client.get("/v1/conversations", headers=headers)
            assert listed.json() == []  # no tidy conversation was created
        assert provider.connections == [None]  # tool-free
        assert setup.review_runs() == ["memory_review:done:none"]

    asyncio.run(scenario())


def test_chat_write_over_budget_starts_a_review(tmp_path: Path) -> None:
    async def scenario() -> None:
        provider = _ReviewProvider()
        setup = _Setup(tmp_path, provider)
        setup.files.ensure_seeded()
        # Just under budget on disk; the chat append crosses it.
        (tmp_path / "MEMORY.md").write_text(_OVER[: MEMORY_BUDGET_BYTES - 10], encoding="utf-8")
        result = await setup.memory.memory_append(_RUN, {"text": "crosses the budget"})
        assert not result.is_error, result.text
        assert len(setup.files.snapshot("memory").data) > MEMORY_BUDGET_BYTES
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await provider.started.wait()
        await setup.settle()
        assert provider.connections == [None]
        assert setup.review_runs() == ["memory_review:done:none"]

    asyncio.run(scenario())


def test_ask_policy_skips_the_review(tmp_path: Path) -> None:
    async def scenario() -> None:
        provider = _ReviewProvider()
        setup = _Setup(tmp_path, provider)
        setup.policy.patch("memory", "ask", setup.policy.read().revision)
        setup.files.ensure_seeded()
        setup.memory.writer.owner_save("memory", _OVER, setup.files.snapshot("memory").sha256)
        await asyncio.sleep(0.05)
        await setup.settle()
        assert provider.connections == []
        assert setup.review_runs() == []

    asyncio.run(scenario())
