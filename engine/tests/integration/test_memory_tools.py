"""Integration test: memory tools write files the next run's prompt carries."""

import asyncio
import sqlite3
from collections.abc import Callable
from pathlib import Path

import pytest

from maxd.agent.prompt import base_system_prompt, build_system_prompt
from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.memory import MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.consolidation import COOLDOWN, MemoryConsolidation
from maxd.memory.files import MemoryFile, MemorySnapshot
from maxd.store.policy import Policy, PolicyStore
from support.gates import FullAutoGate


def _templates(tmp_path: Path) -> Path:
    templates = tmp_path / "defaults"
    templates.mkdir()
    (templates / "SOUL.md").write_text("template soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text("# Memory\n", encoding="utf-8")
    return templates


def test_memory_tools_feed_the_next_system_prompt(tmp_path: Path) -> None:
    async def scenario() -> str:
        files = MemoryFiles(tmp_path / "data", _templates(tmp_path))
        files.ensure_seeded()
        registry = MemoryTools(files, FullAutoGate(), tmp_path / "backups").registry()
        assert [spec.name for spec in registry.specs] == ["memory_write", "memory_append"]
        # The run writes against the revision its own prompt showed it.
        read = files.read()
        assert f'<soul revision="{read.soul_revision}">' in build_system_prompt("Base.", read, "")

        written = await registry.call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "memory_write",
            {"file": "soul", "revision": read.soul_revision, "content": "Answer in verse."},
        )
        assert not written.is_error
        assert "Tell the owner what changed in one sentence" in written.text

        appended = await registry.call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "memory_append",
            {"text": "The owner likes tea."},
        )
        assert not appended.is_error

        return build_system_prompt(base_system_prompt("claude-subscription"), files.read(), "")

    prompt = asyncio.run(scenario())
    assert "\nAnswer in verse.\n</soul revision=" in prompt
    assert "- The owner likes tea." in prompt
    assert "template soul" not in prompt


def _on_loop() -> bool:
    try:
        _ = asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def test_memory_tool_writes_fsync_off_the_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each write syncs to disk, with its check and backup; a worker thread
    does it, never the loop."""
    replace = MemoryFiles.replace_if_current
    append = MemoryFiles.append_memory
    seen: list[tuple[str, bool]] = []

    def spy_replace(
        files: MemoryFiles,
        file: MemoryFile,
        content: str,
        base_sha256: str,
        keep: Callable[[bytes], None],
    ) -> MemorySnapshot:
        seen.append(("write", _on_loop()))
        return replace(files, file, content, base_sha256, keep)

    def spy_append(files: MemoryFiles, text: str) -> MemorySnapshot:
        seen.append(("append", _on_loop()))
        return append(files, text)

    monkeypatch.setattr(MemoryFiles, "replace_if_current", spy_replace)
    monkeypatch.setattr(MemoryFiles, "append_memory", spy_append)

    async def scenario() -> None:
        files = MemoryFiles(tmp_path / "data", _templates(tmp_path))
        files.ensure_seeded()
        registry = MemoryTools(files, FullAutoGate(), tmp_path / "backups").registry()
        run = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
        revision = files.snapshot("memory").revision
        written = await registry.call(
            run, "memory_write", {"file": "memory", "revision": revision, "content": "# M"}
        )
        appended = await registry.call(run, "memory_append", {"text": "Likes tea."})
        assert not written.is_error and not appended.is_error
        # The backup copy was taken on that worker thread too.
        assert len(list((tmp_path / "backups").glob("MEMORY-*.md"))) == 1

    asyncio.run(scenario())
    assert seen == [("write", False), ("append", False)]


class _UnreadablePolicyStore(PolicyStore):
    """A real store whose policy read hits a database error."""

    def read(self) -> Policy:
        raise sqlite3.OperationalError("database is locked")


def _never_launch(_snapshot: str) -> asyncio.Task[None]:
    raise AssertionError("the tidy must not launch when the policy is unreadable")


def _never_refuses() -> None:
    """The tidy refusal of a launcher that is not closing."""


def test_a_policy_read_failure_after_an_append_still_reports_success(tmp_path: Path) -> None:
    """Task 416 (state machine audit N-D-3): the post-write tidy
    notification read the policy outside its guard, so a database error
    there turned a committed append into a reported failure and invited
    a duplicate retry."""

    async def scenario() -> None:
        files = MemoryFiles(tmp_path / "data", _templates(tmp_path))
        files.ensure_seeded()
        # Over budget, so the append's size report reaches the policy read.
        (tmp_path / "data" / "MEMORY.md").write_text(
            "a" * (MEMORY_BUDGET_BYTES + 100) + "\n", encoding="utf-8"
        )
        policy = _UnreadablePolicyStore(tmp_path / "data" / "max.db")
        consolidation = MemoryConsolidation(tmp_path / "data", files, policy, COOLDOWN)
        consolidation.start_with(_never_launch, None, _never_refuses)
        tools = MemoryTools(files, FullAutoGate(), tmp_path / "backups")
        tools.on_memory_change(consolidation.changed)
        appended = await tools.registry().call(
            RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False)),
            "memory_append",
            {"text": "The owner likes tea."},
        )
        assert not appended.is_error
        assert "Appended to MEMORY.md" in appended.text
        text = (tmp_path / "data" / "MEMORY.md").read_text(encoding="utf-8")
        assert text.count("- The owner likes tea.") == 1

    asyncio.run(scenario())
