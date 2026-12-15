"""The real gate, broker, policy and memory tools on an isolated store.

Shared by the SOUL.md and IDENTITY.md policy tests (task 201, review-423).
"""

from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.approvals.broker import ApprovalBroker
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import PolicyStore
from maxd.store.run_queue import MessageRun, enqueue


class StandingMemoryFixture:
    def __init__(self, tmp_path: Path) -> None:
        self.settings = Settings(data_dir=tmp_path)
        self.policy = PolicyStore(self.settings.database_path)
        self.store = ApprovalStore(self.settings.database_path)
        self.broker = ApprovalBroker(self.store, 3)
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
        run = RunContext(record.id, "full_auto", None, record.conversation_id)
        _ = self.tokens.mint(run)
        return run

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
