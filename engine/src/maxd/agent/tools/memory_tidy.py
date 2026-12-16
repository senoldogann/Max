"""The tidy run's lone tool: a bounded MEMORY.md rewrite (task 543 keeps it)."""

import asyncio
import logging
import sqlite3
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.memory_card import full_text_refusal
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.memory.consolidation import MemoryConsolidation
from maxd.memory.diff import line_change

_LOG = logging.getLogger(__name__)
MAX_CONTENT_BYTES = 64 * 1024
_UNWRITABLE = "The memory file could not be written."


class _TidyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    file: Literal["soul", "memory"]
    content: str = Field(max_length=MAX_CONTENT_BYTES)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def consolidation_registry(consolidation: MemoryConsolidation, gate: Gate) -> ToolRegistry:
    """Expose only a bounded MEMORY.md rewrite, never SOUL.md or general assistant tools.

    The write goes through the approval gate first, so a Memory Ask
    reaches the broker before any rewrite and a Block that landed
    mid-tidy supersedes the in-flight write; denied, expired or
    unanswered, ``rewrite`` is never called. The tidy run checks its own
    snapshot instead of a revision, and its backup was taken at start.
    """

    async def write(run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _TidyWrite.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give memory_write file='memory' and Markdown content.", True)
        if request.file != "memory" or not request.content.strip():
            return ToolResult("Consolidation can only write nonempty MEMORY.md.", True)
        if len(request.content.encode("utf-8")) > MAX_CONTENT_BYTES:
            return ToolResult("memory_write content must be at most 64 KB.", True)
        snapshot = consolidation.snapshot_text()
        change = (
            await asyncio.to_thread(line_change, snapshot, request.content)
            if snapshot is not None
            else None
        )
        if change is not None and (refusal := full_text_refusal(change)) is not None:
            return ToolResult(refusal, True)
        target = ToolTarget("", "memory_write", name="memory", text=request.content, change=change)
        decision = await gate.check(run, "memory_write", target)
        if denied := decision.refused_result("Max did not allow this action."):
            return denied
        try:
            refusal = consolidation.rewrite(request.content)
        except (OSError, sqlite3.Error) as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_write", "error": type(error).__name__},
            )
            return ToolResult(_UNWRITABLE, True)
        return ToolResult(refusal or "MEMORY.md updated.", refusal is not None)

    spec = _spec("memory_write", "Replace MEMORY.md with consolidated Markdown.", _TidyWrite)
    return ToolRegistry(((spec, write),))
