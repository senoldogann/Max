"""A SOUL.md write is Memory and System settings at once and always asks (task 201).

The real gate, broker, policy and memory tools on an isolated store.
"""

import asyncio
import sqlite3
from pathlib import Path

import pytest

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
from maxd.store.policy import CategoryId, PolicyStore
from maxd.store.run_queue import MessageRun, enqueue


class _Fixture:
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


def test_a_soul_write_asks_under_both_memory_and_system_settings(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _Fixture(tmp_path)
        fixture.policy.patch("memory", "ask", fixture.policy.read().revision)
        call = fixture.tools.call(fixture.run(), "memory_write", fixture.soul_write())
        task = asyncio.create_task(call)
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.categories == ("memory", "system_settings")
        assert pending.category == "system_settings"
        # The card shows what the write changes, not only the file name.
        rows = {detail.label: detail.value for detail in pending.details}
        assert rows["Change"] == "+1 line, -0 lines"
        assert rows["Adds"] == "- Be terse."
        assert fixture.broker.decide(pending.id, False, fixture.device_id, None) is not None
        assert (await task).is_error

    asyncio.run(scenario())


def _allow_by_hand(fixture: _Fixture, category: CategoryId) -> None:
    """Allow is a loosening the store refuses without device proof; set it directly."""
    with sqlite3.connect(fixture.settings.database_path) as connection, connection:
        connection.execute(
            f'UPDATE permission_policy SET "{category}" = ? WHERE id = 1', ("allow",)
        )


@pytest.mark.parametrize("allow", [False, True])
def test_full_auto_still_asks_for_a_soul_write(tmp_path: Path, allow: bool) -> None:
    """Owner decision 2026-12-11: a SOUL.md write asks in every mode, and an
    Allow on its categories cannot relax it below Ask."""

    async def scenario() -> None:
        fixture = _Fixture(tmp_path)
        if allow:
            _allow_by_hand(fixture, "memory")
            _allow_by_hand(fixture, "system_settings")
        before = (tmp_path / "SOUL.md").read_bytes()
        call = fixture.tools.call(fixture.run(), "memory_write", fixture.soul_write())
        task = asyncio.create_task(call)
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert {detail.label: detail.value for detail in pending.details}["Adds"] == "- Be terse."
        assert (tmp_path / "SOUL.md").read_bytes() == before
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        assert not (await task).is_error
        assert (tmp_path / "SOUL.md").read_bytes() == before + b"- Be terse.\n"

    asyncio.run(scenario())


def test_full_auto_never_asks_for_a_memory_append_or_edit(tmp_path: Path) -> None:
    async def scenario() -> None:
        fixture = _Fixture(tmp_path)
        run = fixture.run()
        appended = await fixture.tools.call(run, "memory_append", {"text": "Likes tea."})
        written = await fixture.tools.call(
            run,
            "memory_edit",
            {
                "ops": [
                    {
                        "kind": "add",
                        "section": "Preferences",
                        "key": "tea-kind",
                        "text": "Drinks black tea.",
                        "source": "said",
                    }
                ]
            },
        )
        assert not appended.is_error and not written.is_error
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


@pytest.mark.parametrize("category", ["memory", "system_settings"])
def test_either_block_refuses_a_soul_write(tmp_path: Path, category: CategoryId) -> None:
    async def scenario() -> None:
        fixture = _Fixture(tmp_path)
        before = (tmp_path / "SOUL.md").read_bytes()
        fixture.policy.patch(category, "block", fixture.policy.read().revision)
        result = await fixture.tools.call(fixture.run(), "memory_write", fixture.soul_write())
        assert result.is_error and f"Blocked by permissions: {category}" in result.text
        assert (tmp_path / "SOUL.md").read_bytes() == before
        assert fixture.store.list(["pending"], 10) == []

    asyncio.run(scenario())


def test_full_auto_still_asks_for_an_identity_write(tmp_path: Path) -> None:
    """Task 540: IDENTITY.md changes only with the owner, like SOUL.md."""

    async def scenario() -> None:
        fixture = _Fixture(tmp_path)
        current = fixture.files.snapshot("identity")
        content = current.data.decode("utf-8").replace("**Name:** Max", "**Name:** Pax")
        call = fixture.tools.call(
            fixture.run(),
            "memory_write",
            {"file": "identity", "revision": current.revision, "content": content},
        )
        task = asyncio.create_task(call)
        await asyncio.sleep(0.05)
        [pending] = fixture.store.list(["pending"], 10)
        assert pending.categories == ("memory", "system_settings")
        rows = {detail.label: detail.value for detail in pending.details}
        assert rows["File"] == "IDENTITY.md"
        assert "**Name:** Max" in (tmp_path / "IDENTITY.md").read_text(encoding="utf-8")
        assert fixture.broker.decide(pending.id, True, fixture.device_id, None) is not None
        assert not (await task).is_error
        assert "**Name:** Pax" in (tmp_path / "IDENTITY.md").read_text(encoding="utf-8")

    asyncio.run(scenario())
