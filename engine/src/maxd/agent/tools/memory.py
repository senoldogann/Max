"""Memory tools: the agent edits SOUL.md and MEMORY.md through the gate."""

import asyncio
import logging
from collections.abc import Callable
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.memory import MEMORY_BUDGET_BYTES, MemoryFiles
from maxd.memory.consolidation import MemoryConsolidation

_LOG = logging.getLogger(__name__)

MAX_CONTENT_BYTES = 64 * 1024


class _Write(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    file: Literal["soul", "memory"]
    content: str = Field(max_length=MAX_CONTENT_BYTES)


class _Append(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=MAX_CONTENT_BYTES)


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _memory_result(prefix: str, byte_count: int) -> ToolResult:
    if byte_count > MEMORY_BUDGET_BYTES:
        return ToolResult(
            f"{prefix} MEMORY.md is over budget: {byte_count} bytes vs the "
            f"{MEMORY_BUDGET_BYTES}-byte budget (MEMORY_BUDGET_BYTES). "
            "Nothing was truncated.",
            False,
        )
    return ToolResult(f"{prefix} MEMORY.md is {byte_count} bytes.", False)


class MemoryTools:
    def __init__(self, files: MemoryFiles, gate: Gate) -> None:
        self._files = files
        self._gate = gate
        self._lock = asyncio.Lock()
        self._changed: Callable[[int], None] | None = None

    def on_memory_change(self, callback: Callable[[int], None]) -> None:
        """Call ``callback`` with MEMORY.md's size after every successful tool change."""
        self._changed = callback

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "memory_write",
                        "Replace SOUL.md (file='soul') or MEMORY.md (file='memory') "
                        "with new Markdown content, at most 64 KB.",
                        _Write,
                    ),
                    self.memory_write,
                ),
                (
                    _spec(
                        "memory_append",
                        "Save one lasting fact or preference the owner told you about themselves "
                        "or how they like to work, as one Markdown bullet. Use it whenever "
                        "you learn one; never store secrets.",
                        _Append,
                    ),
                    self.memory_append,
                ),
            )
        )

    async def memory_write(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _Write.model_validate(arguments)
        except ValidationError:
            return ToolResult(
                "Give memory_write file='soul' or 'memory' and content up to 64 KB.",
                True,
            )
        if len(request.content.encode("utf-8")) > MAX_CONTENT_BYTES:
            return ToolResult("memory_write content must be at most 64 KB.", True)
        decision = await self._gate.check(
            run,
            "memory_write",
            ToolTarget("", "memory_write", name=request.file),
        )
        try:
            async with self._lock:
                if denied := decision.refusal("Max did not allow this action."):
                    return ToolResult(denied, True)
                byte_count = await asyncio.to_thread(
                    self._files.write, request.file, request.content
                )
        except OSError as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_write", "error": type(error).__name__},
            )
            return ToolResult("The memory file could not be written.", True)
        if request.file == "soul":
            return ToolResult(
                "SOUL.md updated. Tell the owner what changed in one sentence.",
                False,
            )
        if self._changed is not None:
            self._changed(byte_count)
        return _memory_result("MEMORY.md updated.", byte_count)

    async def memory_append(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _Append.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give memory_append one line of text up to 64 KB.", True)
        if not request.text.strip() or len(request.text.encode("utf-8")) > MAX_CONTENT_BYTES:
            return ToolResult("Give memory_append one line of text up to 64 KB.", True)
        decision = await self._gate.check(
            run, "memory_append", ToolTarget("", "memory_append", name="memory")
        )
        try:
            async with self._lock:
                if denied := decision.refusal("Max did not allow this action."):
                    return ToolResult(denied, True)
                byte_count = await asyncio.to_thread(self._files.append_memory, request.text)
        except OSError as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_append", "error": type(error).__name__},
            )
            return ToolResult("The memory file could not be written.", True)
        if self._changed is not None:
            self._changed(byte_count)
        return _memory_result("Appended to MEMORY.md.", byte_count)


def consolidation_registry(consolidation: MemoryConsolidation, gate: Gate) -> ToolRegistry:
    """Expose only a bounded MEMORY.md rewrite, never SOUL.md or general assistant tools.

    The write goes through the approval gate first, so a Memory Ask
    reaches the broker before any rewrite and a Block that landed
    mid-tidy supersedes the in-flight write; denied, expired or
    unanswered, ``rewrite`` is never called.
    """

    async def write(run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _Write.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give memory_write file='memory' and Markdown content.", True)
        if request.file != "memory" or not request.content.strip():
            return ToolResult("Consolidation can only write nonempty MEMORY.md.", True)
        if len(request.content.encode("utf-8")) > MAX_CONTENT_BYTES:
            return ToolResult("memory_write content must be at most 64 KB.", True)
        decision = await gate.check(
            run, "memory_write", ToolTarget("", "memory_write", name="memory")
        )
        if denied := decision.refusal("Max did not allow this action."):
            return ToolResult(denied, True)
        try:
            refusal = consolidation.rewrite(request.content)
        except OSError as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_write", "error": type(error).__name__},
            )
            return ToolResult("The memory file could not be written.", True)
        return ToolResult(refusal or "MEMORY.md updated.", refusal is not None)

    return ToolRegistry(
        ((_spec("memory_write", "Replace MEMORY.md with consolidated Markdown.", _Write), write),)
    )
