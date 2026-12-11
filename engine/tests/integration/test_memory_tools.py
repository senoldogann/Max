"""Integration test: memory tools write files the next run's prompt carries."""

import asyncio
from pathlib import Path

import pytest

from maxd.agent.prompt import base_system_prompt, build_system_prompt
from maxd.agent.run_context import RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.memory import MemoryFiles
from maxd.memory.files import MemoryFile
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
        registry = MemoryTools(files, FullAutoGate()).registry()
        assert [spec.name for spec in registry.specs] == ["memory_write", "memory_append"]

        written = await registry.call(
            RunContext("fixture", "full_auto", None),
            "memory_write",
            {"file": "soul", "content": "Answer in verse."},
        )
        assert not written.is_error
        assert "Tell the owner what changed in one sentence" in written.text

        appended = await registry.call(
            RunContext("fixture", "full_auto", None),
            "memory_append",
            {"text": "The owner likes tea."},
        )
        assert not appended.is_error

        contents = files.read()
        return build_system_prompt(
            base_system_prompt("claude-subscription"), contents.soul, contents.memory, ""
        )

    prompt = asyncio.run(scenario())
    assert "<soul>\nAnswer in verse.\n</soul>" in prompt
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
    """Each write syncs to disk; a worker thread does it, never the loop."""
    write = MemoryFiles.write
    append = MemoryFiles.append_memory
    seen: list[tuple[str, bool]] = []

    def spy_write(files: MemoryFiles, file: MemoryFile, content: str) -> int:
        seen.append(("write", _on_loop()))
        return write(files, file, content)

    def spy_append(files: MemoryFiles, text: str) -> int:
        seen.append(("append", _on_loop()))
        return append(files, text)

    monkeypatch.setattr(MemoryFiles, "write", spy_write)
    monkeypatch.setattr(MemoryFiles, "append_memory", spy_append)

    async def scenario() -> None:
        files = MemoryFiles(tmp_path / "data", _templates(tmp_path))
        files.ensure_seeded()
        registry = MemoryTools(files, FullAutoGate()).registry()
        run = RunContext("fixture", "full_auto", None)
        written = await registry.call(run, "memory_write", {"file": "memory", "content": "# M"})
        appended = await registry.call(run, "memory_append", {"text": "Likes tea."})
        assert not written.is_error and not appended.is_error

    asyncio.run(scenario())
    assert seen == [("write", False), ("append", False)]
