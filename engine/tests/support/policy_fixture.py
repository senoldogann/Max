"""A real approval gate, broker and policy store on an isolated database."""

from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.approvals.broker import ApprovalBroker
from maxd.schedules.models import ApprovalMode
from maxd.settings import Settings
from maxd.store import ConversationStore, DeviceTokenStore
from maxd.store.approvals import ApprovalStore
from maxd.store.policy import CategoryId, Choice, PolicyStore
from maxd.store.run_queue import MessageRun, enqueue


class PolicyFixture:
    def __init__(self, tmp_path: Path, timeout: float) -> None:
        self.settings = Settings(data_dir=tmp_path)
        self.policy = PolicyStore(self.settings.database_path)
        self.store = ApprovalStore(self.settings.database_path)
        self.broker = ApprovalBroker(self.store, timeout)
        self.tokens = RunTokens()
        self.gate = ApprovalGate(self.broker, self.tokens, self.policy)
        devices = DeviceTokenStore(self.settings.database_path)
        device_id = devices.device_id(devices.create_device_token("fixture"))
        assert device_id is not None
        self.device_id = device_id
        self._run_tokens: dict[str, str] = {}

    def run(self, mode: ApprovalMode) -> RunContext:
        conversations = ConversationStore(self.settings.database_path)
        conversation = conversations.create_conversation("policy fixture")
        conversations.update_conversation(conversation.id, None, mode)
        record = enqueue(
            self.settings.database_path,
            MessageRun(conversation.id, "fixture", "claude-subscription", mode, None),
        )
        assert record is not None
        run = RunContext(
            record.id,
            mode,
            None,
            record.conversation_id,
            ConversationTaint(False),
            start_rule=record.start_rule,
        )
        self._run_tokens[run.run_id] = self.tokens.mint(run)
        return run

    def token_for(self, run: RunContext) -> str:
        return self._run_tokens[run.run_id]

    def set_policy(self, category: CategoryId, choice: Choice) -> None:
        self.policy.patch(category, choice, self.policy.read().revision)
