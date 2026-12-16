"""The steps every file tool call shares: its arguments, where its path is, and its errors.

A path is resolved (realpath, then the kernel's name) and classified before
the gate; a place refused for the call is refused here, with no card. The
error texts carry paths and line numbers only, never a file's text.
"""

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from maxd.agent.run_context import RunContext
from maxd.agent.tools.registry import ToolResult
from maxd.agent.tools.taint import mark_tainted
from maxd.files.access import FileAccessBlocked
from maxd.files.changes import FileToolError
from maxd.files.journal import JournalDamaged
from maxd.files.office import (
    CellEdit,
    ExcelContent,
    OfficeError,
    PowerPointContent,
    SheetContent,
    WordContent,
)
from maxd.files.operations import os_error_text
from maxd.files.paths import (
    PathClass,
    change_refused,
    classify_path,
    expand_path,
    file_roots,
    holds_refused,
)
from maxd.files.refused import ProtectedPaths
from maxd.files.text import MAX_WRITE_BYTES, EditRefused
from maxd.files.trash import TrashFailed
from maxd.store.conversation_taint import ConversationTaintStore, RunMissingError

logger = logging.getLogger(__name__)

REFUSED = (
    "{path} is in a place Max never reads or changes: its own data, code or app, the "
    "provider's settings, login items, keychains, credentials, browser or mail data, SSH "
    "keys or the system. Do not retry this or an equivalent path."
)
CHANGE_REFUSED = (
    "{path} may be read but never changed: a change there could run a command or move "
    "something Max relies on. Do not retry this or an equivalent path."
)


class FilePathArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    path: str = Field(min_length=1, max_length=4096)


class FileReadArgs(FilePathArgs):
    offset: int = Field(default=1, ge=1)


class FileWriteArgs(FilePathArgs):
    content: str = Field(max_length=MAX_WRITE_BYTES)


class FileEditArgs(FilePathArgs):
    old: str = Field(min_length=1, max_length=MAX_WRITE_BYTES)
    new: str = Field(max_length=MAX_WRITE_BYTES)
    replace_all: bool = False


class OfficeFileArgs(FilePathArgs):
    """One ``office_file`` call; which fields an action takes is checked in
    :mod:`maxd.agent.tools.office_file`, against the path's suffix."""

    action: Literal["create", "append", "replace_text", "set_cells", "append_rows"]
    word: WordContent | None = None
    excel: ExcelContent | None = None
    powerpoint: PowerPointContent | None = None
    cells: list[CellEdit] | None = Field(default=None, max_length=10_000)
    sheet: SheetContent | None = None
    old: str | None = Field(default=None, min_length=1, max_length=MAX_WRITE_BYTES)
    new: str | None = Field(default=None, max_length=MAX_WRITE_BYTES)
    replace_all: bool = False


@dataclass(frozen=True, slots=True)
class Place:
    """Where one call's path is, resolved now."""

    path: Path
    kind: PathClass
    #: A write, an edit, an undo or a move to the Trash is refused here.
    unchangeable: bool
    #: The path may not go to the Trash: a refused root lies inside it, or
    #: it is the home folder or the workspace itself.
    keeps: bool


@dataclass(frozen=True, slots=True)
class Places:
    """The home, data dir, workspace and protected paths one set of tools works over."""

    home: Path
    data_dir: Path
    workspace: Path
    protected: ProtectedPaths

    def place(self, raw: str) -> Place:
        """Resolve and classify ``raw``. Blocking: run it in the file pool."""
        path = expand_path(raw, self.home, self.workspace)
        roots = file_roots(self.home, self.data_dir, self.workspace, self.protected)
        keeps = holds_refused(path, roots) or path in (roots.workspace, roots.home)
        return Place(path, classify_path(path, roots), change_refused(path, roots), keeps)

    def named(self, raw: str) -> Path:
        """The path as given, before it resolves: what a privacy wait names."""
        return self.home / raw.removeprefix("~/") if raw.startswith("~/") else Path(raw)


def refusal(place: Place, changes: bool) -> ToolResult | None:
    """The result that refuses ``place`` for a read (``changes`` False) or a change."""
    if place.kind == "refused":
        return ToolResult(REFUSED.format(path=place.path), True)
    if changes and place.unchangeable:
        return ToolResult(CHANGE_REFUSED.format(path=place.path), True)
    return None


def failure(error: Exception, path: Path) -> ToolResult:
    """The model's result for a file call that raised one of the expected errors."""
    if isinstance(error, OSError) and not isinstance(error, TrashFailed):
        return ToolResult(os_error_text(error, path), True)
    return ToolResult(str(error), True)


#: The errors a file call words for the model; anything else propagates.
EXPECTED_ERRORS: tuple[type[Exception], ...] = (
    FileAccessBlocked,
    FileToolError,
    EditRefused,
    OfficeError,
    TrashFailed,
    JournalDamaged,
    OSError,
)


async def taint_run(store: ConversationTaintStore, run: RunContext, tool: str) -> bool:
    """Mark the conversation before file text enters it; False when it cannot be stored."""
    try:
        await mark_tainted(store, run)
    except (sqlite3.Error, OSError, RunMissingError) as error:
        logger.error(
            "taint_store_failed",
            extra={"run_id": run.run_id, "tool": tool, "error": type(error).__name__},
        )
        return False
    return True
