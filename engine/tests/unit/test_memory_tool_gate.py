"""Unit tests for the memory tools' gate, validation and budget reporting."""

import asyncio
from pathlib import Path

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import GateDecision, ToolTarget
from maxd.agent.tools.memory import MAX_CONTENT_BYTES, MemoryTools
from maxd.memory import MEMORY_BUDGET_BYTES, MemoryFiles
from support.gates import FullAutoGate

_RUN = RunContext("fixture", "full_auto", None)


class DenyGate:
    def __init__(self) -> None:
        self.targets: list[tuple[str, ToolTarget]] = []

    async def check(self, run: RunContext, tool: str, target: ToolTarget) -> GateDecision:
        self.targets.append((tool, target))
        return GateDecision(False, "Owner approval required.")

    def asks_for_risk(self, run: RunContext, tool: str, target: ToolTarget) -> bool:
        return False


def _files(tmp_path: Path) -> MemoryFiles:
    templates = tmp_path / "defaults"
    templates.mkdir()
    (templates / "SOUL.md").write_text("template soul\n", encoding="utf-8")
    (templates / "MEMORY.md").write_text("template memory\n", encoding="utf-8")
    files = MemoryFiles(tmp_path / "data", templates)
    files.ensure_seeded()
    return files


def test_gate_denial_leaves_the_file_unchanged(tmp_path: Path) -> None:
    async def scenario() -> None:
        files = _files(tmp_path)
        gate = DenyGate()
        registry = MemoryTools(files, gate).registry()

        result = await registry.call(
            _RUN,
            "memory_write",
            {"file": "soul", "content": "New soul.\n"},
        )

        assert result.is_error
        assert result.text == "Owner approval required."
        assert gate.targets == [("memory_write", ToolTarget("", "memory_write", name="soul"))]
        assert files.read().soul == "template soul\n"

    asyncio.run(scenario())


def test_invalid_and_oversize_input_is_an_error(tmp_path: Path) -> None:
    async def scenario() -> None:
        files = _files(tmp_path)
        registry = MemoryTools(files, FullAutoGate()).registry()

        wrong_file = await registry.call(
            _RUN,
            "memory_write",
            {"file": "notes", "content": "x"},
        )
        oversize = await registry.call(
            _RUN, "memory_write", {"file": "memory", "content": "x" * (MAX_CONTENT_BYTES + 1)}
        )
        blank_append = await registry.call(_RUN, "memory_append", {"text": "  \n "})
        extra = await registry.call(
            _RUN,
            "memory_append",
            {"text": "Likes tea.", "file": "soul"},
        )

        assert wrong_file.is_error and oversize.is_error
        assert blank_append.is_error and extra.is_error
        assert files.read().memory == "template memory\n"

    asyncio.run(scenario())


def test_over_budget_memory_write_reports_bytes_without_truncating(tmp_path: Path) -> None:
    async def scenario() -> None:
        files = _files(tmp_path)
        registry = MemoryTools(files, FullAutoGate()).registry()
        content = "x" * (MEMORY_BUDGET_BYTES + 1)

        result = await registry.call(
            _RUN,
            "memory_write",
            {"file": "memory", "content": content},
        )

        assert not result.is_error
        assert f"{MEMORY_BUDGET_BYTES + 2} bytes" in result.text
        assert f"{MEMORY_BUDGET_BYTES}-byte budget" in result.text
        assert files.read().memory == f"{content}\n"

    asyncio.run(scenario())
