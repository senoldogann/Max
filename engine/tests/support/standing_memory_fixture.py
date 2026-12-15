"""The real gate, broker, policy and memory tools on an isolated store.

Shared by the SOUL.md and IDENTITY.md policy tests (task 201, review-423).
"""

import asyncio
from pathlib import Path
from typing import cast

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.approvals.broker import ApprovalBroker
from maxd.approvals.types import Approval
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.notify.notifier import PushNotifier
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue
from support.waits import HANG_GUARD_SECONDS


class _CardOpened:
    """Stands in for the push notifier, which the broker calls once the card
    is stored: the event the tests wait on instead of a fixed sleep."""

    def __init__(self) -> None:
        self.opened = asyncio.Event()

    async def approval_needed(self, approval: Approval) -> None:
        del approval
        self.opened.set()


class StandingMemoryFixture:
    def __init__(self, tmp_path: Path) -> None:
        self.settings = Settings(data_dir=tmp_path)
        self.policy = PolicyStore(self.settings.database_path)
        self.store = ApprovalStore(self.settings.database_path)
        self.broker = ApprovalBroker(self.store, 3)
        self._card = _CardOpened()
        self.broker.notify = cast("PushNotifier", self._card)
        self.tokens = RunTokens()
        gate = ApprovalGate(self.broker, self.tokens, self.policy)
        devices = DeviceTokenStore(self.settings.database_path)
        device_id = devices.device_id(devices.create_device_token("fixture"))
        assert device_id is not None
        self.device_id = device_id
        self.files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
        self.files.ensure_seeded()
        backups = tmp_path / "memory-backups"
        self.tools: ToolRegistry = MemoryTools(
            self.files, gate, backups, tmp_path / "maxd.sqlite3"
        ).registry()

    def run(self) -> RunContext:
        conversation = ConversationStore(self.settings.database_path).create_conversation("soul")
        record = enqueue(
            self.settings.database_path,
            MessageRun(conversation.id, "fixture", "claude-subscription", "full_auto", None),
        )
        assert record is not None
        run = RunContext(
            record.id, "full_auto", None, record.require_conversation_id(), ConversationTaint(False)
        )
        _ = self.tokens.mint(run)
        return run

    async def pending_card(self) -> Approval:
        """The one pending card, once the broker has stored it (review of
        PR #423: a fixed 50 ms sleep raced the gate on a loaded machine)."""
        await asyncio.wait_for(self._card.opened.wait(), HANG_GUARD_SECONDS)
        [pending] = self.store.list(["pending"], 10)
        return pending

    def soul_write(self) -> JsonObject:
        """One small change: a line added to the end of the current SOUL.md."""
        current = self.files.snapshot("soul")
        content = current.data.decode("utf-8") + "- Be terse.\n"
        return {"file": "soul", "revision": current.revision, "content": content}

    def identity_write(self, content: str) -> JsonObject:
        """A write of ``content`` to IDENTITY.md at its current revision."""
        current = self.files.snapshot("identity")
        return {"file": "identity", "revision": current.revision, "content": content}

    def identity_text(self) -> str:
        return self.files.snapshot("identity").data.decode("utf-8")
