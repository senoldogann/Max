"""Task 836: startup wires both memory passes (unmeasured audit item 1).

The audit found ``wire_memory_review`` with no caller and the
reflection seam never invoked, so a production install ran zero
reflection or review passes. Both wirings have since landed (tasks
546 and 544); this pins the whole startup path: an over-budget
MEMORY.md starts one review pass when the app is built on the loop
(the daemon's construction), and entering the lifespan starts the
reflection loop, whose first tick reflects one quiet chat. Both go
through the launcher as conversation-less, tool-free runs, and the
shadow reflection records its capture row.
"""

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.mcp_server import LocalMcp
from maxd.agent.tools.memory import MemoryTools
from maxd.api.app import MemoryMaintenance, create_app_with_maintenance
from maxd.approvals.broker import APPROVAL_TIMEOUT_SECONDS, ApprovalBroker
from maxd.browser.driver import BrowserConfig
from maxd.browser.service import HANDOFF_KEEP_SECONDS, BrowserService
from maxd.memory import DEFAULT_TEMPLATES_DIR, MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.consolidation import BACKUP_DIR_NAME, COOLDOWN, MemoryConsolidation
from maxd.memory.reflection_prompt import SYSTEM_PROMPT as REFLECTION_SYSTEM_PROMPT
from maxd.memory.review import REVIEW_SYSTEM_PROMPT
from maxd.model_choice import ModelChoice
from maxd.providers.base import ChatMessage, Done, McpConnection, StreamEvent, TextDelta
from maxd.settings import Settings
from maxd.store.approvals import ApprovalStore
from maxd.store.db import initialize_database
from maxd.store.policy import PolicyStore
from support.gates import FullAutoGate
from support.waits import HANG_GUARD_SECONDS

_OVER = "# Memory\n\n## About you\n\n- " + "x" * (MEMORY_BUDGET_BYTES + 100) + "\n"


class _PassProvider:
    """Answers both passes with no ops; records which pass called."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.connections: list[McpConnection | None] = []
        self.review_started = asyncio.Event()
        self.reflection_started = asyncio.Event()

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[StreamEvent]:
        if system_prompt == REVIEW_SYSTEM_PROMPT:
            self.calls.append("review")
            self.connections.append(mcp)
            self.review_started.set()
        elif system_prompt == REFLECTION_SYSTEM_PROMPT:
            self.calls.append("reflection")
            self.connections.append(mcp)
            self.reflection_started.set()
        yield TextDelta('{"ops": []}')
        yield Done()


def _seed(tmp_path: Path, settings: Settings) -> None:
    """An over-budget MEMORY.md and one chat quiet past the trigger."""
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    (tmp_path / "MEMORY.md").write_text(_OVER, encoding="utf-8")
    initialize_database(settings.database_path)
    now = datetime.now(UTC)
    with sqlite3.connect(settings.database_path) as db:
        db.execute(
            "INSERT INTO conversations (id, title, created_at, kind, memory_reflected_at)"
            " VALUES ('chat-1', 'Chat', ?, 'chat', ?)",
            ((now - timedelta(days=2)).isoformat(), (now - timedelta(days=1)).isoformat()),
        )
        db.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES ('m1', 'chat-1', 'user', 'I drink coffee every morning.', ?)",
            ((now - timedelta(minutes=31)).isoformat(),),
        )


def test_startup_runs_one_review_and_one_reflection_pass(tmp_path: Path) -> None:
    async def scenario() -> None:
        settings = Settings(data_dir=tmp_path)
        _seed(tmp_path, settings)
        provider = _PassProvider()
        files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        memory = MemoryTools(
            files, FullAutoGate(), tmp_path / BACKUP_DIR_NAME, settings.database_path
        )
        browser = BrowserService(BrowserConfig.from_settings(settings), None, HANDOFF_KEEP_SECONDS)
        mcp = LocalMcp(browser, memory.registry(), RunTokens())
        consolidation = MemoryConsolidation(
            tmp_path, files, PolicyStore(settings.database_path), COOLDOWN, memory.writer
        )
        broker = ApprovalBroker(ApprovalStore(settings.database_path), APPROVAL_TIMEOUT_SECONDS)
        # Built on the loop, like the daemon: the startup review
        # recheck attaches and dispatches without waiting for a write.
        app = create_app_with_maintenance(
            settings,
            provider,
            mcp,
            broker,
            MemoryMaintenance(consolidation, memory.writer),
        )

        async def settle() -> None:
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                while app.state.run_tasks:
                    await asyncio.gather(*list(app.state.run_tasks), return_exceptions=True)
                    await asyncio.sleep(0)

        async with asyncio.timeout(HANG_GUARD_SECONDS):
            await provider.review_started.wait()
        await settle()
        # The lifespan runs the reflection loop beside the scheduler;
        # its first tick reflects the quiet chat. Settling the review
        # first keeps the shared background slot free for that tick.
        async with app.router.lifespan_context(app):
            async with asyncio.timeout(HANG_GUARD_SECONDS):
                await provider.reflection_started.wait()
            await settle()
        assert provider.calls == ["review", "reflection"]
        assert provider.connections == [None, None]  # both tool-free
        with sqlite3.connect(settings.database_path) as db:
            runs = db.execute(
                "SELECT kind || ':' || status || ':' || COALESCE(conversation_id, 'none')"
                " FROM runs WHERE kind IN ('memory_review', 'memory_reflection')"
                " ORDER BY rowid"
            ).fetchall()
            captures = db.execute(
                "SELECT proposed, accepted FROM memory_reflection_captures"
            ).fetchall()
            watermark = db.execute(
                "SELECT memory_reflected_message_id FROM conversations WHERE id = 'chat-1'"
            ).fetchall()
        assert [row[0] for row in runs] == [
            "memory_review:done:none",
            "memory_reflection:done:none",
        ]
        assert captures == [(0, 0)]  # the shadow pass recorded its row
        assert watermark == [("m1",)]

    asyncio.run(scenario())
