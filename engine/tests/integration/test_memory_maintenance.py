"""Consolidation through the same run launcher as interactive work, on its own tool tokens."""

import asyncio
import logging
from collections.abc import AsyncIterator
from pathlib import Path
from typing import cast

import httpx
import pytest
from fastapi import FastAPI

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.mcp_server import MCP_PATH, LocalMcp
from maxd.agent.tools.memory import MemoryTools, consolidation_registry
from maxd.agent.tools.registry import ToolRegistry
from maxd.api.app import MemoryMaintenance, create_app_with_maintenance
from maxd.api.auth import API_VERSION
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.json_types import JsonObject
from maxd.memory import DEFAULT_TEMPLATES_DIR, MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.consolidation import BACKUP_DIR_NAME, COOLDOWN, MemoryConsolidation
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    McpConnection,
    StreamEvent,
    TextDelta,
    ToolCall,
)
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, Run, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_RUN = RunContext("owner-chat", "full_auto", None, "fixture-chat", ConversationTaint(False))


def _tidy_run(database_path: Path) -> Run:
    """The one in-flight tidy run, picked by kind.

    Other runs can be in flight beside it: entering the app lifespan
    starts the scheduler, whose first tick launches the daily ideas
    text_job (landq flake, task 849), so the in-flight list as a
    whole is never the tidy alone. It is not a memory_review run:
    the review replaces the tidy only when a writer is wired, and
    these fixtures wire none, so no review pass starts here.
    """
    [tidy_run] = [run for run in RunStore(database_path).list_in_flight() if run.kind == "tidy"]
    return tidy_run


class WaitingProvider:
    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.connections: list[McpConnection | None] = []
        self.started = asyncio.Event()
        self.finish = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        self.prompts.append(messages[-1].text)
        self.connections.append(mcp)
        self.started.set()
        await self.finish.wait()
        yield ToolCall("tidy", "memory_write", '{"content":"private fixture"}')
        yield TextDelta("private fixture")
        yield Done()


class _Setup:
    def __init__(self, tmp_path: Path, provider: WaitingProvider) -> None:
        settings = Settings(data_dir=tmp_path)
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        self.files = files
        self.memory = MemoryTools(
            files, FullAutoGate(), tmp_path / BACKUP_DIR_NAME, tmp_path / "maxd.sqlite3"
        )
        browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
        self.mcp = LocalMcp(browser, self.memory.registry(), RunTokens())
        policy = PolicyStore(settings.database_path)
        consolidation = MemoryConsolidation(tmp_path, files, policy, COOLDOWN, self.memory.writer)
        self.consolidation = consolidation
        self.memory.on_memory_change(consolidation.changed)
        broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
        tidy_tokens = RunTokens()
        self.restricted: ToolRegistry = consolidation_registry(
            consolidation, ApprovalGate(broker, tidy_tokens, policy)
        )
        self.app: FastAPI = create_app_with_maintenance(
            settings,
            provider,
            self.mcp,
            broker,
            MemoryMaintenance(consolidation, tokens=tidy_tokens),
        )

    async def write(self, content: str) -> None:
        # Task 543: MEMORY.md whole-file writes are the owner's save now;
        # memory_write is SOUL.md only. The tidy still hears the change.
        saved = self.memory.writer.owner_save(
            "memory", content, self.files.snapshot("memory").sha256
        )
        self.consolidation.changed(len(saved.data))

    async def append(self, text: str) -> None:
        assert not (await self.memory.memory_append(_RUN, {"text": text})).is_error


async def _scenario(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    provider = WaitingProvider()
    setup = _Setup(tmp_path, provider)
    app = setup.app
    token = DeviceTokenStore(settings.database_path).create_device_token("test")
    headers = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {token}"}

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://max"
    ) as client:
        await setup.write("a" * 16350)
        soul_now = setup.files.snapshot("soul")
        soul_text = soul_now.data.decode("utf-8") + "- Be brief.\n"
        soul = await setup.memory.memory_write(
            _RUN, {"file": "soul", "revision": soul_now.revision, "content": soul_text}
        )
        assert not soul.is_error
        assert not app.state.run_tasks
        await setup.append("crosses the budget")
        assert len(app.state.run_tasks) == 1
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await provider.started.wait()
        # One copy from the owner save, then the tidy's own.
        backups = sorted((tmp_path / "memory-backups").glob("MEMORY-*.md"))
        assert len(backups) == 2
        assert backups[-1].read_bytes() == (tmp_path / "MEMORY.md").read_bytes()
        assert backups[-1].stat().st_size > MEMORY_BUDGET_BYTES
        assert 'memory_write(file="memory")' in provider.prompts[0]
        assert "every distinct fact" in provider.prompts[0]
        connection = provider.connections[0]
        assert connection is not None
        await setup.append("one more fact")
        assert len(app.state.run_tasks) == 1
        tidy_run = _tidy_run(settings.database_path)
        edit = await setup.restricted.call(
            RunContext(
                tidy_run.id,
                "full_auto",
                None,
                tidy_run.require_conversation_id(),
                ConversationTaint(False),
            ),
            "memory_write",
            {"file": "memory", "content": "stale rewrite"},
        )
        assert edit.is_error and "changed during" in edit.text
        assert "one more fact" in (tmp_path / "MEMORY.md").read_text(encoding="utf-8")
        provider.finish.set()
        await asyncio.gather(*app.state.run_tasks)
        await setup.append("within cooldown")
        assert not app.state.run_tasks
        response = await client.get("/v1/activity", headers=headers, params={"limit": 10})
        assert response.status_code == 200
        rows = cast(list[JsonObject], response.json())
        assert [row["title"] for row in rows] == ["Tidy up memory"]
        assert rows[0]["engine_title_kind"] == "memory_tidy"
        # The tidy conversation is an engine chat: out of the list
        # (task 565), opened by id from its Activity row.
        listed = await client.get("/v1/conversations", headers=headers)
        assert listed.status_code == 200
        assert listed.json() == []
        tidy_chat = await client.get(
            f"/v1/conversations/{rows[0]['conversation_id']}", headers=headers
        )
        assert tidy_chat.json()["title_kind"] == "memory_tidy"
        assert tidy_chat.json()["preview_kind"] == "memory_tidy_prompt"
        chat = await client.get(
            f"/v1/conversations/{rows[0]['conversation_id']}/messages", headers=headers
        )
        assert chat.status_code == 200 and "private fixture" not in chat.text
        assert [(m["role"], m["text_kind"]) for m in chat.json()] == [
            ("user", "memory_tidy_prompt")
        ]
        events = await client.get(f"/v1/runs/{rows[0]['id']}/events", headers=headers)
        assert events.status_code == 200 and "private fixture" not in events.text
        assert "memory_write" in events.text

    restarted = _Setup(tmp_path, WaitingProvider())
    await restarted.append("still within cooldown")
    assert not restarted.app.state.run_tasks
    assert len(list((tmp_path / "memory-backups").glob("MEMORY-*.md"))) == 2


def test_crossing_memory_budget_starts_one_visible_run(tmp_path: Path) -> None:
    asyncio.run(_scenario(tmp_path))


async def _exercise_mcp_boundary(setup: _Setup, provider: WaitingProvider) -> None:
    """The tidy token opens nothing on /mcp; the rewrite is registry-only.

    The tidy MCP endpoint is removed (task 546): the legacy tidy run's
    restricted registry is exercised in-process until the final
    removal slice deletes it with these tests.
    """
    app = setup.app
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 12345)),
            base_url="http://127.0.0.1",
            headers={"Accept": "application/json, text/event-stream"},
        ) as client,
    ):
        listing = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        connection = provider.connections[0]
        assert connection is not None
        limited = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {connection.token}"}
        chat_token = setup.mcp.tokens.mint(
            RunContext("chat-run", "full_auto", None, "fixture-chat", ConversationTaint(False))
        )
        broad = {"X-Max-API": str(API_VERSION), "Authorization": f"Bearer {chat_token}"}
        assert (
            await client.post("/mcp/memory-tidy", json=listing, headers=limited)
        ).status_code == 404
        assert (await client.post(MCP_PATH, json=listing, headers=limited)).status_code == 401
        assert (await client.post(MCP_PATH, json=listing, headers=broad)).status_code == 200
        tidy_run = _tidy_run(setup.app.state.settings.database_path)
        write = await setup.restricted.call(
            RunContext(
                tidy_run.id,
                "full_auto",
                None,
                tidy_run.require_conversation_id(),
                ConversationTaint(False),
            ),
            "memory_write",
            {"file": "memory", "content": "tidier"},
        )
        assert not write.is_error
        twice = await setup.restricted.call(
            _RUN, "memory_write", {"file": "memory", "content": "twice"}
        )
        assert twice.is_error
        provider.finish.set()
        await asyncio.gather(*app.state.run_tasks)


async def _restricted_scenario(tmp_path: Path) -> None:
    provider = WaitingProvider()
    setup = _Setup(tmp_path, provider)
    restricted = setup.restricted
    assert [spec.name for spec in restricted.specs] == ["memory_write"]
    await setup.write("a" * 17000)
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        await provider.started.wait()
    soul = await restricted.call(_RUN, "memory_write", {"file": "soul", "content": "no"})
    assert soul.is_error
    browse = await restricted.call(_RUN, "browser_navigate", {"url": "http://example.test/"})
    assert browse.is_error
    oversized = await restricted.call(
        _RUN, "memory_write", {"file": "memory", "content": "x" * 18000}
    )
    assert oversized.is_error
    await _exercise_mcp_boundary(setup, provider)
    assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == "tidier\n"


def test_tidy_run_can_only_write_memory_once(tmp_path: Path) -> None:
    """Landq flake (task 849): the lifespan scheduler's daily ideas
    text_job can be in flight beside the tidy, so the tidy is picked
    by kind, never by unpacking every in-flight run."""
    asyncio.run(_restricted_scenario(tmp_path))


def test_tidy_selection_ignores_a_second_in_flight_run(tmp_path: Path) -> None:
    """Landq flake (task 849): entering the app lifespan starts the
    scheduler, whose first tick launches the daily ideas text_job
    beside the tidy when the local hour is at or past 09:00, so
    list_in_flight() held two runs and unpacking it as the tidy alone
    raised ValueError under load. Force that second run here so the
    selection is exercised at any hour."""

    async def scenario() -> None:
        provider = WaitingProvider()
        setup = _Setup(tmp_path, provider)
        await setup.write("a" * 17000)
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await provider.started.wait()
        database_path = setup.app.state.settings.database_path
        ideas = ConversationStore(database_path).engine_conversation("Generate ideas", "ideas")
        RunStore(database_path).create_run(ideas.id, kind="text_job")
        await _exercise_mcp_boundary(setup, provider)
        assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == "tidier\n"

    asyncio.run(scenario())


def test_growth_during_tidy_warns_without_undoing_owner_edit(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        provider = WaitingProvider()
        setup = _Setup(tmp_path, provider)
        await setup.write("a" * 17000)
        original = (tmp_path / "MEMORY.md").stat().st_size
        await setup.append("do not lose this edit")
        final = (tmp_path / "MEMORY.md").stat().st_size
        provider.finish.set()
        await asyncio.gather(*setup.app.state.run_tasks)
        assert (tmp_path / "MEMORY.md").stat().st_size == final
        assert any(
            record.message == "memory_consolidation_grew"
            and vars(record)["before_bytes"] == original
            and vars(record)["after_bytes"] == final
            for record in caplog.records
        )

    with caplog.at_level(logging.WARNING):
        asyncio.run(scenario())


def test_the_tidy_run_needs_its_own_tokens(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
    tokens = RunTokens()
    memory = MemoryTools(
        files, FullAutoGate(), tmp_path / BACKUP_DIR_NAME, tmp_path / "maxd.sqlite3"
    )
    consolidation = MemoryConsolidation(
        tmp_path, files, PolicyStore(tmp_path / "maxd.sqlite3"), COOLDOWN, memory.writer
    )
    mcp = LocalMcp(browser, memory.registry(), tokens)
    broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
    with pytest.raises(ValueError, match="own run tokens"):
        _ = create_app_with_maintenance(
            settings,
            WaitingProvider(),
            mcp,
            broker,
            MemoryMaintenance(consolidation, tokens=tokens),
        )
