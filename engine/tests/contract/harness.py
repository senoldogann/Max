"""The permission contract harness (task 367 part 1).

One environment is the production path on an isolated data folder: the
registry ``main.tool_registry`` builds (owner control, goal, memory and
recall tools, the tainting wrapper), served by a real ``LocalMcp`` on the
real app, with a fake Mac driver and a local page server. Choices are set
through the device API, with a signed device proof when a change loosens.
Each environment builds its own browser service (the app lifespan
closes it at shutdown, as in production) with its profile outside the
data folder, so a copied folder never carries browser state. ``run_commands`` has no tool
yet (tasks 321/322), so its probe is ``gate_result`` plus the stored
choice; a guard test fails once a registered tool resolves to it.
"""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TypeVar, cast
from uuid import uuid4

import httpx
from fastapi import FastAPI

from contract.doubles import (
    Credentials,
    Driver,
    Handle,
    Provider,
    Result,
    copy_folder,
    fresh_credentials,
)
from contract.env_api import ApiMixin
from contract.table import APPLICABLE, DESKTOP_LABELS, FIRST_CALL, expected_for, probe_targets
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.api.app import create_app_with_approvals
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.desktop.service import DesktopService
from maxd.main import tool_registry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.schedules.models import ApprovalMode
from maxd.settings import Settings
from maxd.store import ConversationStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import CATEGORIES, CategoryId, Choice, PolicyStore, gate_result
from maxd.store.run_queue import MessageRun, enqueue

__all__ = ["Env", "copy_folder"]

T = TypeVar("T")


class Env(ApiMixin):
    """The production registry, app and gate on one data folder."""

    def __init__(
        self,
        data_dir: Path,
        browser_root: Path,
        page_url: str,
        credentials: Credentials | None,
    ) -> None:
        self.data_dir = data_dir
        self.settings = Settings(data_dir=data_dir)
        self.policy = PolicyStore(self.settings.database_path)
        self.store = ApprovalStore(self.settings.database_path)
        self.broker = ApprovalBroker(self.store, 30)
        self.tokens = RunTokens()
        self.gate = ApprovalGate(self.broker, self.tokens, self.policy)
        self.files = MemoryFiles(data_dir, DEFAULT_TEMPLATES_DIR)
        self.files.ensure_seeded()
        self.driver = Driver()
        self.desktop = DesktopService(self.driver)
        self.browser_root = browser_root
        self.browser = self._new_browser()
        self.page_url = page_url
        memory_tools = MemoryTools(self.files, self.gate, data_dir / "memory-backups")
        self.registry: ToolRegistry = tool_registry(
            self.settings, self.browser, self.desktop, self.gate, memory_tools
        )
        self.mcp = LocalMcp(self.browser, self.registry, self.tokens)
        self.app: FastAPI = create_app_with_approvals(
            self.settings, Provider(), self.mcp, self.broker
        )
        self.credentials = credentials or fresh_credentials(self.settings.database_path, "phone")
        self.client: httpx.AsyncClient | None = None

    def _new_browser(self) -> BrowserService:
        root = self.browser_root / uuid4().hex
        return BrowserService(
            BrowserConfig(root / "profile", root / "runs", channel=None, headless=True),
            None,
            HANDOFF_KEEP_SECONDS,
        )

    @asynccontextmanager
    async def open(self) -> AsyncGenerator[Env]:
        """Run the app lifespan (startup recovery) and the API client.

        A fresh LocalMcp and app per open: the MCP session manager runs
        once per instance, and reopening is a restart of the transport.
        """
        self.desktop = DesktopService(self.driver)
        self.browser = self._new_browser()
        memory_tools = MemoryTools(self.files, self.gate, self.data_dir / "memory-backups")
        self.registry = tool_registry(
            self.settings, self.browser, self.desktop, self.gate, memory_tools
        )
        self.mcp = LocalMcp(self.browser, self.registry, self.tokens)
        self.app = create_app_with_approvals(self.settings, Provider(), self.mcp, self.broker)
        async with (
            self.app.router.lifespan_context(self.app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1"
            ) as client,
        ):
            self.client = client
            try:
                yield self
            finally:
                self.client = None
                await self.desktop.close()

    def write_policy(self, choices: Mapping[CategoryId, Choice]) -> None:
        """Arrange the whole policy directly, bypassing the API.

        Only for arranging states the API would take many PATCHes to
        reach; the matrix sets every choice through the API.
        """
        assignments = ", ".join(f'"{category}" = ?' for category in CATEGORIES)
        with sqlite3.connect(self.settings.database_path) as connection, connection:
            connection.execute(
                f"UPDATE permission_policy SET {assignments}, revision = revision + 1 WHERE id = 1",
                tuple(choices[category] for category in CATEGORIES),
            )

    def raw_choice(self, category: CategoryId) -> bytes:
        """The stored choice bytes, read raw so a reset cannot hide."""
        with sqlite3.connect(self.settings.database_path) as connection:
            connection.text_factory = bytes
            row = connection.execute(
                f'SELECT "{category}" FROM permission_policy WHERE id = 1'
            ).fetchone()
        assert row is not None
        return cast(bytes, row[0])

    def approval_count(self) -> int:
        with sqlite3.connect(self.settings.database_path) as connection:
            row = connection.execute("SELECT COUNT(*) FROM approvals").fetchone()
        return int(row[0])

    def new_run(self, mode: ApprovalMode) -> Handle:
        """A fresh conversation in ``mode`` with a queued run bound to it."""
        conversations = ConversationStore(self.settings.database_path)
        conversation = conversations.create_conversation("contract")
        if conversation.approval_mode != mode:
            # New chats default to Full Auto; Ask Risky is a tightening.
            conversations.update_conversation(conversation.id, None, mode)
        return self.run_in(conversation.id, mode)

    def run_in(self, conversation_id: str, mode: ApprovalMode) -> Handle:
        record = enqueue(
            self.settings.database_path,
            MessageRun(conversation_id, "contract", "claude-subscription", mode, None),
        )
        assert record is not None
        run = RunContext(
            record.id, mode, None, ConversationTaint(False), start_rule=record.start_rule
        )
        return Handle(run, self.tokens.mint(run), conversation_id)

    async def call(self, handle: Handle, tool: str, arguments: JsonObject) -> Result:
        """One real LocalMcp ``tools/call`` request as the run."""
        assert self.client is not None, "open the env first"
        body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        response = await self.client.post(
            "/mcp",
            json=body,
            headers={
                "Authorization": f"Bearer {handle.token}",
                "Accept": "application/json, text/event-stream",
            },
        )
        assert response.status_code == 200, response.text
        payload = cast(dict[str, object], response.json())
        result = cast(dict[str, object], payload["result"])
        content = cast(list[dict[str, object]], result["content"])
        text = "\n".join(str(item.get("text", "")) for item in content)
        return Result(text, bool(result["isError"]))

    async def probe_call(self, handle: Handle, category: CategoryId) -> Result:
        """The category's real tool call; see ``APPLICABLE`` for carriers."""
        if category == "web_browsing":
            return await self.call(handle, "browser_navigate", {"url": self.page_url})
        if category == "desktop_control":
            return await self.call(handle, "desktop_look", {})
        if category == "memory":
            revision = self.files.snapshot("memory").revision
            content = f"contract probe {uuid4().hex}\n"
            return await self.call(
                handle,
                "memory_write",
                {"file": "memory", "revision": revision, "content": content},
            )
        self._aim_driver(category)
        look = await self.call(handle, "desktop_look", {})
        if look.is_error:
            return look
        step: JsonObject = (
            {"action": "press", "ref": "a1", "key": "return"}
            if category == "system_settings"
            else {"action": "click", "ref": "a1"}
        )
        return await self.call(handle, "desktop_act", {"steps": [step]})

    def _aim_driver(self, category: CategoryId) -> None:
        if category == "system_settings":
            self.driver.app, self.driver.role, self.driver.label = (
                "com.apple.Terminal",
                "AXTextArea",
                "",
            )
        else:
            self.driver.app, self.driver.role = "test.editor", "AXButton"
            self.driver.label = DESKTOP_LABELS[category]

    async def expect_probe(
        self,
        handle: Handle,
        category: CategoryId,
        choices: Mapping[CategoryId, Choice],
        mode: ApprovalMode,
    ) -> None:
        """Probe and assert the table's decision, card and all."""
        want = expected_for(APPLICABLE[category], choices, mode)
        if category == "run_commands":
            stored = self.policy.read().choice_for(category)
            got = gate_result(category, stored, mode, handle.run.taint.is_set())
            assert got == want, (category, choices[category], mode, got, want)
            return
        before = self.approval_count()
        task = asyncio.create_task(self.probe_call(handle, category))
        pending = await self.await_card(task, handle)
        if pending is not None:
            first = expected_for(FIRST_CALL[category], choices, mode)
            if want == "block" and first == "ask":
                # The carrier asks on the look, so the act that the
                # target Blocks is never reached by the probe sequence.
                # Deny the look, then prove the Block at the real gate
                # for the act's own target (the pairwise table covers
                # carrier x risk combinations in full).
                await self.decide(pending.id, False)
                assert (await task).is_error
                target = probe_targets(self.page_url)[category]
                refused = await self.gate.check(handle.run, "desktop_act", target)
                assert (
                    not refused.allowed and f"Blocked by permissions: {category}" in refused.reason
                )
                assert self.approval_count() == before + 1
                return
            assert want == "ask", (category, choices, mode, pending.categories)
            card = FIRST_CALL[category] if first == "ask" else APPLICABLE[category]
            assert pending.categories == card, (category, pending.categories, card)
            await self.decide(pending.id, False)
            result = await task
            assert result.is_error and "did not approve" in result.text, result
            assert self.approval_count() == before + 1
            return
        result = await task
        assert self.approval_count() == before, (category, "a card was created")
        if want == "allow":
            assert not result.is_error, (category, choices, mode, result)
        elif want == "block":
            assert result.is_error and "Blocked by permissions" in result.text, result
        else:
            raise AssertionError(f"{category} {choices} {mode}: expected a card, got {result}")

    async def await_card(self, task: asyncio.Task[T], handle: Handle) -> Approval | None:
        """The run's pending card once it exists, or None when done."""
        async with asyncio.timeout(20):
            while not task.done():
                pending = [
                    row
                    for row in self.store.list(["pending"], 50)
                    if row.run_id == handle.run.run_id
                ]
                if pending:
                    # The row lands before the broker registers its
                    # waiter; give it a beat so decide() finds it.
                    await asyncio.sleep(0.05)
                    return pending[0]
                await asyncio.sleep(0.01)
        return None

    async def taint(self, handle: Handle) -> None:
        """Taint through the real wrapper: read the local page."""
        result = await self.call(handle, "browser_navigate", {"url": self.page_url})
        assert not result.is_error, result
        assert handle.run.taint.is_set()
