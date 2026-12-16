"""Memory tool calls through the real gate, classified by what the owner sees."""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from maxd.agent.run_context import RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFile, MemoryFiles
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS

#: Lines an owner writes by hand that the exact-whitespace rule would
#: refuse: a nested bullet, a double space, a trailing space and an emoji
#: with its variation selector (U+2764 U+FE0F).
SEEDED_LINES = (
    "\n- Parent rule\n"
    "  - Child rule old\n"
    "Keep it short.  Really.\n"
    "Trailing space line \n"
    "Show warmth \u2764\ufe0f always.\n"
)


@dataclass(frozen=True, slots=True)
class MemoryWrites:
    fixture: PolicyFixture
    files: MemoryFiles
    tools: ToolRegistry


@dataclass(frozen=True, slots=True)
class Outcome:
    """``card``: a card was allowed and the call succeeded; ``allowed``: no
    card and success; ``refused``: an error with no card."""

    kind: Literal["card", "allowed", "refused"]
    text: str


def memory_writes(tmp_path: Path) -> MemoryWrites:
    """Seeded memory files with ``SEEDED_LINES`` added to both, and the tools."""
    fixture = PolicyFixture(tmp_path, 30)
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    contents = files.read()
    seeded: tuple[tuple[MemoryFile, str], ...] = (
        ("soul", contents.soul),
        ("memory", contents.memory),
    )
    for file, text in seeded:
        snapshot = files.snapshot(file)
        _ = files.replace_if_current(file, text + SEEDED_LINES, snapshot.sha256, lambda _: None)
    tools = MemoryTools(
        files, fixture.gate, tmp_path / "memory-backups", fixture.settings.database_path
    ).registry()
    return MemoryWrites(fixture, files, tools)


def text_of(writes: MemoryWrites, file: MemoryFile) -> str:
    return writes.files.snapshot(file).data.decode("utf-8")


def write_args(writes: MemoryWrites, file: MemoryFile, content: str) -> JsonObject:
    return {"file": file, "revision": writes.files.snapshot(file).revision, "content": content}


async def call_and_allow(
    writes: MemoryWrites, run: RunContext, tool: str, arguments: JsonObject
) -> Outcome:
    """Call ``tool``; Allow the one card it raises, if any."""
    task = asyncio.create_task(writes.tools.call(run, tool, arguments))
    async with asyncio.timeout(HANG_GUARD_SECONDS):
        while not task.done():
            if pending := writes.fixture.store.list(["pending"], 10):
                [card] = pending
                decided = writes.fixture.broker.decide(
                    card.id, True, writes.fixture.device_id, None
                )
                assert decided is not None
                result = await task
                assert not result.is_error, result.text
                return Outcome("card", result.text)
            await asyncio.sleep(0.01)
    result = task.result()
    return Outcome("refused" if result.is_error else "allowed", result.text)
