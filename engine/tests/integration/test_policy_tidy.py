"""Memory policy reaches the nightly tidy (task 156).

Block skips before backup or dispatch; Ask goes through the broker
before the rewrite, and unanswered it expires with the approval
timeout: the tidy run ends done (skipped, not failed), MEMORY.md is
unchanged, and its Activity row says so.
"""

import asyncio
import socket
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import httpx
import uvicorn

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.memory import MemoryTools, consolidation_registry
from maxd.agent.tools.registry import ToolRegistry, ToolResult
from maxd.api.app import MemoryMaintenance, create_app_with_maintenance
from maxd.api.auth import API_VERSION
from maxd.approvals.broker import ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.json_types import JsonObject
from maxd.memory import DEFAULT_TEMPLATES_DIR, MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore, RunStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS


class _TidyProvider:
    """Calls the tidy rewrite tool on the restricted registry in-process.

    The tidy MCP endpoint is removed (task 546); the legacy tidy run
    is exercised directly until the final removal slice deletes it
    with these tests.
    """

    def __init__(self, registry: ToolRegistry, database_path: Path) -> None:
        self.registry = registry
        self.database_path = database_path
        self.results: list[ToolResult] = []

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncGenerator[StreamEvent]:
        assert mcp is not None
        # Landq flake (task 849): the daily ideas text_job can be in
        # flight beside the tidy; pick the tidy by kind.
        [run] = [r for r in RunStore(self.database_path).list_in_flight() if r.kind == "tidy"]
        self.results.append(
            await self.registry.call(
                RunContext(
                    run.id,
                    "full_auto",
                    None,
                    run.require_conversation_id(),
                    ConversationTaint(False),
                ),
                "memory_write",
                {"file": "memory", "content": "tidy fact\n"},
            )
        )
        yield TextDelta("done")
        yield Done()


class _Setup:
    def __init__(self, tmp_path: Path, timeout: float) -> None:
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.settings = Settings(data_dir=tmp_path, port=self.port)
        self.policy = PolicyStore(self.settings.database_path)
        self.files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        self.files.ensure_seeded()
        self.memory = MemoryTools(
            self.files, FullAutoGate(), tmp_path / "memory-backups", tmp_path / "maxd.sqlite3"
        )
        browser = BrowserService(
            BrowserConfig.from_settings(self.settings), None, HANDOFF_KEEP_SECONDS
        )
        self.broker = ApprovalBroker(ApprovalStore(self.settings.database_path), timeout)
        self.consolidation = MemoryConsolidation(
            tmp_path, self.files, self.policy, COOLDOWN, self.memory.writer
        )
        self.memory.on_memory_change(self.consolidation.changed)
        tidy_tokens = RunTokens()
        tidy_gate = ApprovalGate(self.broker, tidy_tokens, self.policy)
        registry = consolidation_registry(self.consolidation, tidy_gate)
        self.provider = _TidyProvider(registry, self.settings.database_path)
        self.app = create_app_with_maintenance(
            self.settings,
            self.provider,
            LocalMcp(browser, self.memory.registry(), RunTokens()),
            self.broker,
            MemoryMaintenance(self.consolidation, tokens=tidy_tokens),
        )
        devices = DeviceTokenStore(self.settings.database_path)
        self.headers = {
            "X-Max-API": str(API_VERSION),
            "Authorization": f"Bearer {devices.create_device_token('phone')}",
        }

    @asynccontextmanager
    async def serve(self) -> AsyncGenerator[None]:
        server = uvicorn.Server(uvicorn.Config(self.app, log_config=None, access_log=False))
        task = asyncio.create_task(server.serve(sockets=[self.listener]))
        try:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while not server.started:
                    await asyncio.sleep(0.01)
            yield
        finally:
            server.should_exit = True
            await task
            self.listener.close()

    def set_memory(self, choice: str) -> None:
        assert choice in ("ask", "block")
        self.policy.patch("memory", choice, self.policy.read().revision)  # type: ignore[arg-type]

    async def write_over_budget(self) -> None:
        # Task 543: whole-file MEMORY.md writes are owner saves.
        saved = self.memory.writer.owner_save(
            "memory",
            "a" * (MEMORY_BUDGET_BYTES + 100),
            self.files.snapshot("memory").sha256,
        )
        self.consolidation.changed(len(saved.data))

    def second_in_flight_run(self) -> None:
        """Force the landq flake's second run (task 849): serving enters
        the lifespan, whose scheduler first tick launches the daily
        ideas text_job beside the tidy once MEMORY.md is no longer the
        seeded template, at or after 09:00 local. Plant that run so
        the tidy selection is exercised at any hour."""
        ideas = ConversationStore(self.settings.database_path).engine_conversation(
            "Generate ideas", "ideas"
        )
        RunStore(self.settings.database_path).create_run(ideas.id, kind="text_job")


def test_memory_block_skips_the_tidy_before_backup_or_dispatch(tmp_path: Path) -> None:
    """Landq flake (task 849): serving enters the lifespan, whose
    scheduler first tick can launch the daily ideas text_job, so
    run_tasks as a whole is never the tidy alone. Assert on the
    tidy itself: no tidy run in flight, no tidy tool call made."""

    async def scenario() -> None:
        setup = _Setup(tmp_path, 3)
        setup.set_memory("block")
        async with setup.serve():
            await setup.write_over_budget()
            await asyncio.sleep(0.1)
            in_flight = RunStore(setup.settings.database_path).list_in_flight()
            assert [run for run in in_flight if run.kind == "tidy"] == []
            assert setup.provider.results == []
            # Only the agent write's own copy: the tidy never backed up.
            [backup] = (tmp_path / "memory-backups").glob("MEMORY-*.md")
            assert len(backup.read_bytes()) <= MEMORY_BUDGET_BYTES
            assert len((tmp_path / "MEMORY.md").read_bytes()) > MEMORY_BUDGET_BYTES

    asyncio.run(scenario())


def test_unanswered_memory_ask_expires_and_the_tidy_ends_skipped(tmp_path: Path) -> None:
    """Landq flake (task 849): the daily ideas text_job can be in
    flight beside the tidy, so the tidy is picked by kind, never by
    unpacking every in-flight run."""

    async def scenario() -> None:
        setup = _Setup(tmp_path, 0.3)
        setup.set_memory("ask")
        async with setup.serve():
            setup.second_in_flight_run()
            await setup.write_over_budget()
            before = (tmp_path / "MEMORY.md").read_bytes()
            await asyncio.wait_for(asyncio.gather(*setup.app.state.run_tasks), HANG_GUARD_SECONDS)
            assert (tmp_path / "MEMORY.md").read_bytes() == before
            [result] = setup.provider.results
            assert result.is_error
            [expired] = setup.broker.store.list(["expired"], 10)
            assert expired.category == "memory"
            assert expired.categories == ("memory",)
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{setup.port}",
                timeout=HANG_GUARD_SECONDS,
                trust_env=False,
            ) as client:
                response = await client.get(
                    "/v1/activity", headers=setup.headers, params={"limit": 10}
                )
            rows = cast(list[JsonObject], response.json())
            [row] = [item for item in rows if item["title"] == "Tidy up memory"]
            # Skipped, not failed: done run, finished row, plain reason.
            assert row["state"] == "finished"
            assert row["kind"] == "chat"
            assert row["detail"] == "Skipped: memory approval expired without an answer"
            assert row["error_code"] is None

    asyncio.run(scenario())


def test_approved_memory_ask_lets_the_tidy_rewrite(tmp_path: Path) -> None:
    """Landq flake (task 849): as above, with the ask approved."""

    async def scenario() -> None:
        setup = _Setup(tmp_path, 10)
        setup.set_memory("ask")
        async with setup.serve():
            setup.second_in_flight_run()
            await setup.write_over_budget()
            pending = setup.broker.store.list(["pending"], 10)
            for _ in range(100):
                pending = setup.broker.store.list(["pending"], 10)
                if pending:
                    break
                await asyncio.sleep(0.05)
            [card] = pending
            assert card.categories == ("memory",)
            devices = DeviceTokenStore(setup.settings.database_path)
            device_id = devices.device_id(devices.create_device_token("mac"))
            assert device_id is not None
            assert setup.broker.decide(card.id, True, device_id, None) is not None
            await asyncio.wait_for(asyncio.gather(*setup.app.state.run_tasks), HANG_GUARD_SECONDS)
            assert (tmp_path / "MEMORY.md").read_text(encoding="utf-8") == "tidy fact\n"
            [result] = setup.provider.results
            assert not result.is_error

    asyncio.run(scenario())
