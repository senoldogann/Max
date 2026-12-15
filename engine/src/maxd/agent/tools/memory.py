"""Memory tools: IDENTITY.md, SOUL.md and MEMORY.md through the gate (task 543).

MEMORY.md changes are keyed ops (``memory_edit``; ``memory_append`` is an
alias adding into Preferences); ``memory_write`` is IDENTITY.md or SOUL.md. Writes
go through ``MemoryWriter`` under the one lock, with history in the store.
Scheduled runs are refused every memory write tool. A SOUL.md write, and
any write while the conversation is tainted, must be small enough for the
approval card to show every line it adds and removes (``memory_card``,
task 319).
"""

import asyncio
import logging
import sqlite3
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import cast

from pydantic import BaseModel, ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.taint import TAINTED_CARD_REFUSAL
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.memory_card import (
    WRITE_NAMES,
    scheduled_result,
    tainted_write_refusal,
    unshowable_result,
    untainted_write_refusal,
)
from maxd.agent.tools.memory_edit import (
    MAX_CONTENT_BYTES,
    AppendRequest,
    EditRequest,
    WriteRequest,
    alias_op,
    card_change,
    changed_result,
    full_text_result,
    outside_copy,
    parse_ops,
    parse_write,
    refusal_result,
    success_result,
    visible_keys,
)
from maxd.agent.tools.memory_tidy import consolidation_registry
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.approvals.card_fit import stored_text_fits_card
from maxd.erase_generation import ERASE_GENERATION
from maxd.memory import MEMORY_BUDGET_BYTES, MemoryFile, MemoryFiles
from maxd.memory.backups import back_up
from maxd.memory.diff import line_change
from maxd.memory.entries import Applied, Dropped
from maxd.memory.entry_ops import apply_ops
from maxd.memory.files import MemoryChangedError
from maxd.memory.writer import MemoryWriter
from maxd.store.memory_history import MemoryHistoryStore

_LOG = logging.getLogger(__name__)

#: How many recent (run, file) pairs remember the hash of what the run wrote.
WRITES_REMEMBERED = 256

_UNREADABLE = "The memory file could not be read."
_UNWRITABLE = "The memory file could not be written."
_STALE = "Memory was not changed: op 1 was refused (stale_base). Nothing was written."


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


class MemoryTools:
    def __init__(
        self,
        files: MemoryFiles,
        gate: Gate,
        backups: Path,
        database_path: Path,
    ) -> None:
        self._files = files
        self._gate = gate
        self._backups = backups
        self._store = MemoryHistoryStore(database_path)
        self._writer = MemoryWriter.production(files, self._store, backups)
        self._lock = asyncio.Lock()
        self._changed: Callable[[int], None] | None = None
        self._soul_changed: Callable[[str, str], None] | None = None
        self._written: OrderedDict[tuple[str, MemoryFile], str] = OrderedDict()
        #: (run, revision) pairs handed MEMORY.md's full text because the
        #: prompt copy was cut; their next edit may proceed.
        self._handed_full: OrderedDict[tuple[str, str], None] = OrderedDict()

    @property
    def writer(self) -> MemoryWriter:
        return self._writer

    def on_memory_change(self, callback: Callable[[int], None]) -> None:
        self._changed = callback

    def on_soul_change(self, callback: Callable[[str, str], None]) -> None:
        self._soul_changed = callback

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "memory_write",
                        "Replace IDENTITY.md (file='identity', at most 8 KB) or SOUL.md "
                        "(file='soul', at most 64 KB) with new nonempty Markdown. Pass the "
                        "revision you last read; if the file changed since, nothing is "
                        "written and you "
                        "get its current text to read again. Make one small change per "
                        "write: the owner must see all of it. For MEMORY.md use memory_edit.",
                        WriteRequest,
                    ),
                    self.memory_write,
                ),
                (
                    _spec(
                        "memory_edit",
                        "Change MEMORY.md by keyed ops: at most 5, all-or-nothing. "
                        "add {section, key, text, source}, update {key, text, "
                        "source}, move {key, section}, remove {key, reason}. "
                        "Sections: About you, Preferences, People, Projects, "
                        "Routines, How-to, Lessons. Text is one line, at most 240 "
                        "characters, in the owner's language; keys are short "
                        "readable slugs. Never store secrets, temporary facts, or "
                        "anything the owner did not say or the work did not verify.",
                        EditRequest,
                    ),
                    self.memory_edit,
                ),
                (
                    _spec(
                        "memory_append",
                        "Save one lasting fact or preference the owner told you, in "
                        "Preferences. Prefer memory_edit; never store secrets.",
                        AppendRequest,
                    ),
                    self.memory_append,
                ),
            )
        )

    async def memory_write(self, run: RunContext, arguments: JsonObject) -> ToolResult:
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
            return ToolResult(_UNREADABLE, True)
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
            return ToolResult(_UNWRITABLE, True)
        if file == "soul" and self._soul_changed is not None:
            soul_changed = self._soul_changed
            self._notify("soul", lambda: soul_changed(run.run_id, run.conversation_id))
        return ToolResult(
            f"{name} updated, revision {written.revision}. "
            "Tell the owner what changed in one sentence.",
            False,
        )

    async def memory_edit(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        if run.schedule_id is not None:
            return scheduled_result("memory_edit", None)
        read_at = ERASE_GENERATION.current()
        try:
            current = self._files.snapshot("memory")
            text = current.data.decode("utf-8")
            messages = await asyncio.to_thread(self._store.owner_messages, run.conversation_id)
        except (OSError, UnicodeDecodeError, sqlite3.Error):
            return ToolResult(_UNREADABLE, True)
        evidence = messages[-1][1] if messages else None
        ops = parse_ops(arguments, text, evidence)
        if isinstance(ops, ToolResult):
            return ops
        copy_keys = visible_keys(text)
        handed = (run.run_id, current.revision) in self._handed_full
        if copy_keys is not None and not handed and outside_copy(ops, text, copy_keys):
            self._handed_full[(run.run_id, current.revision)] = None
            while len(self._handed_full) > WRITES_REMEMBERED:
                _ = self._handed_full.popitem(last=False)
            return full_text_result(current)
        dry = await asyncio.to_thread(
            lambda: apply_ops(
                text,
                ops,
                self._store.key_state(),
                datetime.now().astimezone().date(),
                actor="chat",
                owner_messages=messages,
                copy_keys=None if handed else copy_keys,
            )
        )
        if dry.dropped and not dry.rows:
            if all(drop.reason == "unchanged" for drop in dry.dropped):
                return success_result(dry, current)
            return refusal_result(dry)
        # The same forgotten-text check the writer runs, before the
        # card: the owner is never asked to approve a write that the
        # writer would then refuse as forgotten.
        forgotten = await asyncio.to_thread(self._writer.forgotten_text_ops, ops, messages)
        if forgotten:
            return refusal_result(Applied(text, (), (Dropped(forgotten[0], "forgotten"),)))
        change, forgotten_keys = await asyncio.to_thread(card_change, text, dry)
        if run.taint.is_set() and (
            refusal := await asyncio.to_thread(tainted_write_refusal, text, dry.text, change)
        ):
            # The owner approves the diff itself (task 319).
            return unshowable_result("memory_edit", "MEMORY.md", refusal)
        target = ToolTarget(
            "",
            "memory_edit",
            name="memory",
            text=None if forgotten_keys else dry.text,
            change=change,
            forgotten=forgotten_keys,
        )
        decision = await self._gate.check(run, "memory_edit", target)
        try:
            async with self._lock:
                if denied := decision.refused_result("Max did not allow this action."):
                    return denied
                # The base is checked here, after the gate: an owner save
                # during the Ask wait drops the op as stale_base.
                outcome = await asyncio.to_thread(
                    lambda: self._writer.apply(
                        ops,
                        actor="chat",
                        owner_messages=messages,
                        copy_keys=None if handed else copy_keys,
                        read_at=read_at,
                    )
                )
        except MemoryChangedError:
            return ToolResult(_STALE, True)
        except (OSError, UnicodeDecodeError, sqlite3.Error) as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_edit", "error": type(error).__name__},
            )
            return ToolResult(_UNWRITABLE, True)
        if outcome.applied.dropped and not outcome.applied.rows:
            if all(drop.reason == "unchanged" for drop in outcome.applied.dropped):
                return success_result(outcome.applied, outcome.snapshot)
            return refusal_result(outcome.applied)
        self._remember(run.run_id, "memory", outcome.snapshot.sha256)
        self._notify_memory(len(outcome.snapshot.data))
        return success_result(outcome.applied, outcome.snapshot)

    async def memory_append(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        if run.schedule_id is not None:
            return scheduled_result("memory_append", None)
        try:
            request = AppendRequest.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give memory_append one line of text up to 64 KB.", True)
        if not request.text.strip() or len(request.text.encode("utf-8")) > MAX_CONTENT_BYTES:
            return ToolResult("Give memory_append one line of text up to 64 KB.", True)
        if run.taint.is_set() and not stored_text_fits_card(request.text):
            return unshowable_result("memory_append", "MEMORY.md", TAINTED_CARD_REFUSAL)
        read_at = ERASE_GENERATION.current()
        try:
            current = self._files.snapshot("memory")
            text = current.data.decode("utf-8")
            messages = await asyncio.to_thread(self._store.owner_messages, run.conversation_id)
        except (OSError, UnicodeDecodeError, sqlite3.Error):
            return ToolResult(_UNREADABLE, True)
        evidence = messages[-1][1] if messages else None
        op = alias_op(request.text, text, evidence)
        dry = apply_ops(
            text,
            (op,),
            self._store.key_state(),
            datetime.now().astimezone().date(),
            actor="chat",
            owner_messages=messages,
            copy_keys=None,
        )
        if dry.dropped and not dry.rows:
            if all(drop.reason == "key_exists" for drop in dry.dropped):
                return ToolResult(
                    f"Already in MEMORY.md, revision {current.revision}. Nothing was written.",
                    False,
                )
            return refusal_result(dry, via_append=True)
        forgotten = await asyncio.to_thread(self._writer.forgotten_text_ops, (op,), messages)
        if forgotten:
            return refusal_result(
                Applied(text, (), (Dropped(forgotten[0], "forgotten"),)), via_append=True
            )
        change = await asyncio.to_thread(line_change, text, dry.text)
        target = ToolTarget("", "memory_append", name="memory", text=request.text, change=change)
        decision = await self._gate.check(run, "memory_append", target)
        try:
            async with self._lock:
                if denied := decision.refused_result("Max did not allow this action."):
                    return denied
                outcome = await asyncio.to_thread(
                    lambda: self._writer.apply(
                        (op,),
                        actor="chat",
                        owner_messages=messages,
                        copy_keys=None,
                        read_at=read_at,
                    )
                )
        except MemoryChangedError:
            return ToolResult(_STALE, True)
        except (OSError, UnicodeDecodeError, sqlite3.Error) as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_append", "error": type(error).__name__},
            )
            return ToolResult(_UNWRITABLE, True)
        if outcome.applied.dropped and not outcome.applied.rows:
            if all(drop.reason == "key_exists" for drop in outcome.applied.dropped):
                return ToolResult(
                    f"Already in MEMORY.md, revision {outcome.snapshot.revision}. "
                    "Nothing was written.",
                    False,
                )
            return refusal_result(outcome.applied, via_append=True)
        self._remember(run.run_id, "memory", outcome.snapshot.sha256)
        self._notify_memory(len(outcome.snapshot.data))
        byte_count = len(outcome.snapshot.data)
        prefix = f"Appended to MEMORY.md, revision {outcome.snapshot.revision}."
        if byte_count > MEMORY_BUDGET_BYTES:
            return ToolResult(
                f"{prefix} MEMORY.md is over budget: {byte_count} bytes vs the "
                f"{MEMORY_BUDGET_BYTES}-byte budget (MEMORY_BUDGET_BYTES). "
                "Nothing was truncated.",
                False,
            )
        return ToolResult(f"{prefix} MEMORY.md is {byte_count} bytes.", False)

    def _notify_memory(self, byte_count: int) -> None:
        if self._changed is not None:
            changed = self._changed
            self._notify("memory", lambda: changed(byte_count))

    def _notify(self, file: MemoryFile, notify: Callable[[], None]) -> None:
        """A listener failure is logged, never returned (N-D-3)."""
        try:
            notify()
        except Exception as error:
            _LOG.warning(
                "memory_change_notification_failed",
                extra={"file": file, "error": type(error).__name__},
            )

    def _keep_copy(self, run_id: str, file: MemoryFile, replaced: bytes) -> None:
        """Back up what a write replaces, unless this run wrote it last."""
        if self._written.get((run_id, file)) == sha256(replaced).hexdigest():
            return
        back_up(self._backups, file, replaced, datetime.now(UTC).astimezone())

    def _remember(self, run_id: str, file: MemoryFile, written_sha256: str) -> None:
        key = (run_id, file)
        self._written[key] = written_sha256
        self._written.move_to_end(key)
        while len(self._written) > WRITES_REMEMBERED:
            _ = self._written.popitem(last=False)


__all__ = ["MAX_CONTENT_BYTES", "MemoryTools", "changed_result", "consolidation_registry"]
