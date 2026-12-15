"""Shared fixtures for the task 543 forget-review regression tests:
a memory tools registry on a temp data dir, owner messages, ops."""

import asyncio
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.memory import MemoryTools
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult
from maxd.memory import DEFAULT_TEMPLATES_DIR, MemoryFiles
from maxd.store.db import initialize_database
from support.gates import FullAutoGate

RUN = RunContext("fixture", "full_auto", None, "fixture-chat", ConversationTaint(False))
BASE = datetime.now(UTC)


def setup(tmp_path: Path, memory: str) -> tuple[MemoryFiles, ToolRegistry]:
    files = MemoryFiles(tmp_path, DEFAULT_TEMPLATES_DIR)
    files.ensure_seeded()
    _ = (tmp_path / "MEMORY.md").write_text(memory, encoding="utf-8")
    initialize_database(tmp_path / "maxd.sqlite3")
    tools = MemoryTools(files, FullAutoGate(), tmp_path / "backups", tmp_path / "maxd.sqlite3")
    return files, tools.registry()


def owner(tmp_path: Path, text: str, at: datetime) -> None:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        _ = connection.execute(
            "INSERT OR IGNORE INTO conversations (id, title, created_at) VALUES (?, ?, ?)",
            ("fixture-chat", "chat", at.isoformat()),
        )
        _ = connection.execute(
            "INSERT INTO messages (id, conversation_id, role, text, created_at)"
            " VALUES (?, ?, 'user', ?, ?)",
            (f"m-{at.isoformat()}-{len(text)}", "fixture-chat", text, at.isoformat()),
        )


def edit(registry: ToolRegistry, ops: list[JsonObject]) -> ToolResult:
    return asyncio.run(registry.call(RUN, "memory_edit", {"ops": list(ops)}))


def forget(registry: ToolRegistry, key: str) -> ToolResult:
    return edit(registry, [{"kind": "remove", "key": key, "reason": "forget"}])


def add(key: str, text: str, section: str = "About you", quote: str | None = None) -> JsonObject:
    op: JsonObject = {
        "kind": "add",
        "section": section,
        "key": key,
        "text": text,
        "source": "said",
    }
    if quote is not None:
        op["quote"] = quote
    return op


def history_texts(tmp_path: Path) -> list[str]:
    with sqlite3.connect(tmp_path / "maxd.sqlite3") as connection:
        rows = connection.execute("SELECT before_text, after_text FROM memory_changes").fetchall()
    return [text for row in rows for text in row if text]
