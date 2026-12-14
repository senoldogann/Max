"""Memory tools: the agent edits SOUL.md, MEMORY.md and LESSONS.md through the gate.

A whole-file write names the revision the run read (the prompt's section
tag or a memory tool result). The file is re-read inside the write and
replaced only while it still has that revision, the same compare-and-swap
the owner's editor uses, so an owner edit made since is never silently
overwritten. A SOUL.md write must be small enough for the approval card to
show every line it adds and removes. Before a replace, the file's previous
bytes are kept as a private backup, unless they are what this run itself
last wrote, so one run cannot rotate the owner's copies out.
"""

import asyncio
import logging
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from pathlib import Path
from typing import Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from maxd.agent.prompt import section
from maxd.agent.run_context import RunContext
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import JsonObject, ToolRegistry, ToolResult, ToolSpec
from maxd.approvals.presentation import change_fits_card
from maxd.memory import LESSONS_BUDGET_BYTES, MEMORY_BUDGET_BYTES, MemoryFile, MemoryFiles
from maxd.memory.consolidation import MemoryConsolidation, back_up
from maxd.memory.diff import line_change
from maxd.memory.files import MemoryChangedError, MemorySnapshot

_LOG = logging.getLogger(__name__)

MAX_CONTENT_BYTES = 64 * 1024
#: How many recent (run, file) pairs remember the hash of what the run wrote.
WRITES_REMEMBERED = 256

_FILE_NAME: dict[MemoryFile, str] = {
    "soul": "SOUL.md",
    "memory": "MEMORY.md",
    "lessons": "LESSONS.md",
}
_BUDGET_BYTES: dict[MemoryFile, int] = {
    "memory": MEMORY_BUDGET_BYTES,
    "lessons": LESSONS_BUDGET_BYTES,
}
_WRITE_USAGE = (
    "Give memory_write file='soul', 'memory' or 'lessons', the revision you last read, "
    "and nonempty content up to 64 KB."
)
_REVISION_USAGE = (
    "memory_write needs revision: the 16-hex revision attribute of the <soul>, "
    "<memory> or <lessons> tag you read, or the newer revision your last memory "
    "tool result gave. Nothing was written."
)
_SOUL_TOO_LARGE = (
    "This SOUL.md change is too large for the owner to see in full on the approval "
    "card, so nothing was written. Make one small SOUL.md change per memory_write: "
    "add, edit or remove one short line, then write the next change."
)
_UNREADABLE = "The memory file could not be read."
_UNWRITABLE = "The memory file could not be written."


class _Write(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    file: Literal["soul", "memory", "lessons"]
    revision: str = Field(
        pattern=r"^[0-9a-f]{16}$",
        description="The revision of the <soul>, <memory> or <lessons> tag you read, "
        "or the newer one a memory tool result gave you.",
    )
    content: str = Field(max_length=MAX_CONTENT_BYTES)


@dataclass(frozen=True, slots=True)
class _Replaced:
    written: MemorySnapshot


@dataclass(frozen=True, slots=True)
class _Stale:
    """The file changed since the run read it; nothing was written."""

    current: MemorySnapshot


class _TidyWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    file: Literal["soul", "memory"]
    content: str = Field(max_length=MAX_CONTENT_BYTES)


class _Append(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str = Field(min_length=1, max_length=MAX_CONTENT_BYTES)
    file: Literal["memory", "lessons"] = Field(
        default="memory",
        description="'memory' (default) for a fact about the owner; "
        "'lessons' for a working note about how you do the work.",
    )


def _spec(name: str, description: str, model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(name, description, cast(JsonObject, model.model_json_schema()))


def _budget_result(file: MemoryFile, prefix: str, byte_count: int) -> ToolResult:
    budget = _BUDGET_BYTES[file]
    if byte_count > budget:
        return ToolResult(
            f"{prefix} {_FILE_NAME[file]} is over budget: {byte_count} bytes vs the "
            f"{budget}-byte budget. Nothing was truncated.",
            False,
        )
    return ToolResult(f"{prefix} {_FILE_NAME[file]} is {byte_count} bytes.", False)


def changed_result(file: MemoryFile, current: MemorySnapshot) -> ToolResult:
    """Nothing was written: hand the run the file's current text, as it is on
    disk, inside a fence its text cannot forge, to read again."""
    revision = current.revision
    fenced = section(file, current.data.decode("utf-8").strip(), revision)
    return ToolResult(
        f"{_FILE_NAME[file]} changed since you read it, so nothing was written. "
        f"Read it again: its current text is below, revision {revision}, and only "
        f'</{file} revision="{revision}"> ends it. Apply your change to this text '
        f'and call memory_write again with revision="{revision}".\n\n{fenced}',
        True,
    )


def _parse_write(arguments: JsonObject) -> _Write | ToolResult:
    try:
        request = _Write.model_validate(arguments)
    except ValidationError as error:
        if any(detail["loc"] == ("revision",) for detail in error.errors()):
            return ToolResult(_REVISION_USAGE, True)
        return ToolResult(_WRITE_USAGE, True)
    if not request.content.strip():
        return ToolResult("memory_write needs nonempty content. Nothing was written.", True)
    if len(request.content.encode("utf-8")) > MAX_CONTENT_BYTES:
        return ToolResult("memory_write content must be at most 64 KB.", True)
    return request


class MemoryTools:
    def __init__(self, files: MemoryFiles, gate: Gate, backups: Path) -> None:
        self._files = files
        self._gate = gate
        self._backups = backups
        self._lock = asyncio.Lock()
        self._changed: Callable[[int], None] | None = None
        self._soul_changed: Callable[[str, str], None] | None = None
        self._written: OrderedDict[tuple[str, MemoryFile], str] = OrderedDict()
        #: (run, revision) pairs handed a budgeted file's full text because
        #: the prompt copy was truncated; their next write may proceed.
        self._handed_full: OrderedDict[tuple[str, str], None] = OrderedDict()

    def on_memory_change(self, callback: Callable[[int], None]) -> None:
        """Call ``callback`` with MEMORY.md's size after every successful tool change."""
        self._changed = callback

    def on_soul_change(self, callback: Callable[[str, str], None]) -> None:
        """Call ``callback`` with the run and chat IDs after every SOUL.md write."""
        self._soul_changed = callback

    def registry(self) -> ToolRegistry:
        return ToolRegistry(
            (
                (
                    _spec(
                        "memory_write",
                        "Replace SOUL.md (file='soul'), MEMORY.md (file='memory') or "
                        "LESSONS.md (file='lessons', your own working notes) "
                        "with new nonempty Markdown content, at most 64 KB. Pass the "
                        "revision you last read; if the file changed since, nothing is "
                        "written and you get its current text to read again. Make one "
                        "small SOUL.md change per write: the owner must see all of it.",
                        _Write,
                    ),
                    self.memory_write,
                ),
                (
                    _spec(
                        "memory_append",
                        "Save one lasting note as one Markdown bullet. file='memory' "
                        "(the default): a fact or preference the owner told you about "
                        "themselves or how they like to work. file='lessons': your own "
                        "working note — a site's quirks, a device's or app's name, a way "
                        "that worked, a mistake not to repeat. Use it whenever you learn "
                        "one; never store secrets.",
                        _Append,
                    ),
                    self.memory_append,
                ),
            )
        )

    async def memory_write(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        request = _parse_write(arguments)
        if isinstance(request, ToolResult):
            return request
        try:
            current = self._files.snapshot(request.file)
            previous = current.data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return ToolResult(_UNREADABLE, True)
        if current.revision != request.revision:
            return changed_result(request.file, current)
        if request.file in _BUDGET_BYTES and self._prompt_copy_truncated(
            run, request.file, current, previous
        ):
            return self._full_text_result(request.file, current)
        # Off the loop: comparing even bounded texts can take a while.
        change = await asyncio.to_thread(line_change, previous, request.content)
        if request.file == "soul" and not change_fits_card(change):
            return ToolResult(_SOUL_TOO_LARGE, True)
        target = ToolTarget(
            "", "memory_write", name=request.file, text=request.content, change=change
        )
        decision = await self._gate.check(run, "memory_write", target)
        try:
            async with self._lock:
                if denied := decision.refusal("Max did not allow this action."):
                    return ToolResult(denied, True)
                outcome = await asyncio.to_thread(self._replace, run.run_id, request)
                if isinstance(outcome, _Stale):
                    return changed_result(request.file, outcome.current)
                self._remember(run.run_id, request.file, outcome.written.sha256)
        except (OSError, UnicodeDecodeError) as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_write", "error": type(error).__name__},
            )
            return ToolResult(_UNWRITABLE, True)
        return self._written_result(run, request.file, outcome.written)

    def _prompt_copy_truncated(
        self, run: RunContext, file: MemoryFile, current: MemorySnapshot, previous: str
    ) -> bool:
        """Whether this write must first be handed the file's full text.

        Over its budget (MEMORY.md 16 KiB, LESSONS.md 8 KiB) the prompt
        copy is head/tail truncated, so a whole-file write from it would
        silently drop the middle. The first write naming the current
        revision gets the full text back and writes nothing; the next
        write naming that revision proceeds. Under budget nothing changes.
        """
        if len(previous.strip().encode("utf-8")) <= _BUDGET_BYTES[file]:
            return False
        key = (run.run_id, current.revision)
        if key in self._handed_full:
            return False
        self._handed_full[key] = None
        while len(self._handed_full) > WRITES_REMEMBERED:
            _ = self._handed_full.popitem(last=False)
        return True

    def _full_text_result(self, file: MemoryFile, current: MemorySnapshot) -> ToolResult:
        handed = changed_result(file, current)
        return ToolResult(
            f"{_FILE_NAME[file]} is over the {_BUDGET_BYTES[file] // 1024} KiB prompt "
            "budget, so your prompt copy was "
            "truncated and nothing was written yet. Its full current text is "
            f"below, revision {current.revision}. Apply your change to this text "
            f'and call memory_write again with revision="{current.revision}".\n\n'
            + handed.text.split("\n\n", 1)[1],
            True,
        )

    def _replace(self, run_id: str, request: _Write) -> _Replaced | _Stale:
        """On a worker thread: replace the file while it still has the revision
        the run read. The final check, the backup copy and the replace run
        under the process-wide memory write lock in ``replace_if_current``, so
        the owner's editor cannot commit between them.
        """
        current = self._files.snapshot(request.file)
        if current.revision != request.revision:
            return _Stale(current)
        keep = partial(self._keep_copy, run_id, request.file)
        try:
            written = self._files.replace_if_current(
                request.file, request.content, current.sha256, keep
            )
        except MemoryChangedError:
            return _Stale(self._files.snapshot(request.file))
        return _Replaced(written)

    def _notify(self, file: MemoryFile, notify: Callable[[], None]) -> None:
        """Tell a listener about a committed write.

        The write is already saved when this runs, so a listener failure
        is logged, never returned: a failed result would make the model
        retry and add the same line twice.
        """
        try:
            notify()
        except Exception as error:
            _LOG.warning(
                "memory_change_notification_failed",
                extra={"file": file, "error": type(error).__name__},
            )

    def _written_result(
        self, run: RunContext, file: MemoryFile, written: MemorySnapshot
    ) -> ToolResult:
        """On the loop: report a write and tell the listeners."""
        if file == "soul":
            if self._soul_changed is not None:
                soul_changed = self._soul_changed
                self._notify(file, lambda: soul_changed(run.run_id, run.conversation_id))
            return ToolResult(
                f"SOUL.md updated, revision {written.revision}. "
                "Tell the owner what changed in one sentence.",
                False,
            )
        if file == "memory" and self._changed is not None:
            changed = self._changed
            self._notify(file, lambda: changed(len(written.data)))
        return _budget_result(
            file, f"{_FILE_NAME[file]} updated, revision {written.revision}.", len(written.data)
        )

    def _keep_copy(self, run_id: str, file: MemoryFile, replaced: bytes) -> None:
        """Back up what a write replaces, unless it is what this run last wrote:
        the run's starting state and any edit someone else made since are kept."""
        if self._written.get((run_id, file)) == sha256(replaced).hexdigest():
            return
        back_up(self._backups, file, replaced, datetime.now(UTC))

    def _remember(self, run_id: str, file: MemoryFile, written_sha256: str) -> None:
        key = (run_id, file)
        self._written[key] = written_sha256
        self._written.move_to_end(key)
        while len(self._written) > WRITES_REMEMBERED:
            _ = self._written.popitem(last=False)

    async def memory_append(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = _Append.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give memory_append one line of text up to 64 KB.", True)
        if not request.text.strip() or len(request.text.encode("utf-8")) > MAX_CONTENT_BYTES:
            return ToolResult("Give memory_append one line of text up to 64 KB.", True)
        target = ToolTarget("", "memory_append", name=request.file, text=request.text)
        decision = await self._gate.check(run, "memory_append", target)
        append = (
            self._files.append_memory if request.file == "memory" else self._files.append_lessons
        )
        try:
            async with self._lock:
                if denied := decision.refusal("Max did not allow this action."):
                    return ToolResult(denied, True)
                appended = await asyncio.to_thread(append, request.text)
                self._remember(run.run_id, request.file, appended.sha256)
        except OSError as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_append", "error": type(error).__name__},
            )
            return ToolResult(_UNWRITABLE, True)
        byte_count = len(appended.data)
        if request.file == "memory" and self._changed is not None:
            changed = self._changed
            self._notify(request.file, lambda: changed(byte_count))
        return _budget_result(
            request.file,
            f"Appended to {_FILE_NAME[request.file]}, revision {appended.revision}.",
            byte_count,
        )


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
        target = ToolTarget("", "memory_write", name="memory", text=request.content, change=change)
        decision = await gate.check(run, "memory_write", target)
        if denied := decision.refusal("Max did not allow this action."):
            return ToolResult(denied, True)
        try:
            refusal = consolidation.rewrite(request.content)
        except OSError as error:
            _LOG.warning(
                "memory_tool_failed",
                extra={"tool": "memory_write", "error": type(error).__name__},
            )
            return ToolResult(_UNWRITABLE, True)
        return ToolResult(refusal or "MEMORY.md updated.", refusal is not None)

    spec = _spec("memory_write", "Replace MEMORY.md with consolidated Markdown.", _TidyWrite)
    return ToolRegistry(((spec, write),))
