"""``memory_write``: IDENTITY.md and SOUL.md whole-file writes (task 540).

Split out of ``memory.py`` (review-423) the way ``memory_card.py`` was:
the write body lives here, ``MemoryTools`` keeps the registry, the
MEMORY.md tools and the shared lock, writer and bookkeeping this write
is handed. A scheduled run is refused; a write that read its file
before an owner erase is refused as changed; the change must fit the
approval card whole (``memory_card``, task 319). An approved write
notifies the owner through ``changed``, for IDENTITY.md as for SOUL.md.
"""

import asyncio
import logging
import sqlite3
from collections.abc import Callable
from functools import partial
from typing import Literal

from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.memory_card import (
    WRITE_NAMES,
    scheduled_result,
    tainted_write_refusal,
    unshowable_result,
    untainted_write_refusal,
)
from maxd.agent.tools.memory_edit import changed_result, parse_write
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.erase_generation import ERASE_GENERATION
from maxd.memory import MemoryFile, MemoryFiles
from maxd.memory.diff import line_change
from maxd.memory.files import MemoryChangedError
from maxd.memory.writer import MemoryWriter

_LOG = logging.getLogger(__name__)

UNREADABLE = "The memory file could not be read."
UNWRITABLE = "The memory file could not be written."


class StandingWrite:
    """One IDENTITY.md or SOUL.md write through the gate, under the lock
    ``MemoryTools`` shares with the MEMORY.md tools."""

    def __init__(
        self,
        files: MemoryFiles,
        gate: Gate,
        writer: MemoryWriter,
        lock: asyncio.Lock,
        remember: Callable[[str, MemoryFile, str], None],
        keep_copy: Callable[[str, MemoryFile, bytes], None],
        changed: Callable[[Literal["identity", "soul"], RunContext], None],
    ) -> None:
        self._files = files
        self._gate = gate
        self._writer = writer
        self._lock = lock
        self._remember = remember
        self._keep_copy = keep_copy
        self._changed = changed

    async def write(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        if run.schedule_id is not None:
            return scheduled_result("memory_write", arguments)
        request = parse_write(arguments)
        if isinstance(request, ToolResult):
            return request
        file, name = request.file, WRITE_NAMES[request.file]
        # A write that read its file before an owner erase is refused as
        # changed, as memory edits are (recheck-386-r2, fix 2).
        read_at = ERASE_GENERATION.current()
        try:
            current = self._files.snapshot(file)
            previous = current.data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return ToolResult(UNREADABLE, True)
        if current.revision != request.revision:
            return changed_result(file, current)
        change = await asyncio.to_thread(line_change, previous, request.content)
        # Tainted, the owner approves the diff itself, so a change the
        # card cannot show whole is refused before the gate (task 319),
        # and recorded as unshowable (task 387). Untainted, the IDENTITY.md
        # and SOUL.md card-fit rule applies, with a size refusal and a
        # specific one for hidden characters.
        refusal = (
            await asyncio.to_thread(tainted_write_refusal, previous, request.content, change)
            if run.taint.is_set()
            else untainted_write_refusal(file, change)
        )
        if refusal is not None:
            return unshowable_result("memory_write", name, refusal)
        target = ToolTarget("", "memory_write", name=file, text=request.content, change=change)
        decision = await self._gate.check(run, "memory_write", target)
        try:
            async with self._lock:
                if denied := decision.refused_result("Max did not allow this action."):
                    return denied
                keep = partial(self._keep_copy, run.run_id, file)
                try:
                    written = await asyncio.to_thread(
                        self._writer.standing_write,
                        file,
                        request.content,
                        current.sha256,
                        keep,
                        read_at,
                    )
                except MemoryChangedError:
                    return changed_result(file, self._files.snapshot(file))
                self._remember(run.run_id, file, written.sha256)
        except (OSError, UnicodeDecodeError, sqlite3.Error) as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_write", "error": type(error).__name__},
            )
            return ToolResult(UNWRITABLE, True)
        self._changed(file, run)
        return ToolResult(
            f"{name} updated, revision {written.revision}. "
            "Tell the owner what changed in one sentence.",
            False,
        )
