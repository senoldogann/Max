"""The file tools in a temp home, through the real gate, policy and taint stores.

Nothing here touches the owner's home or Trash: the home, the data dir and
the Trash are folders under the test's temp dir.
"""

import asyncio
import shutil
import sqlite3
from collections.abc import Awaitable
from datetime import UTC, datetime
from pathlib import Path

from maxd.agent.run_context import ConversationTaint, RunContext
from maxd.agent.tools.file_steps import Places
from maxd.agent.tools.files import FileTools
from maxd.agent.tools.registry import Handler, JsonObject, ToolResult
from maxd.files.access import ACCESS_TIMEOUT_SECONDS, FileAccess
from maxd.files.journal import JOURNAL_DIR_NAME, UndoJournal
from maxd.files.refused import ProtectedPaths
from maxd.files.trash import Trasher
from maxd.schedules.models import ApprovalMode
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.file_taint import FileTaintStore
from support.policy_fixture import PolicyFixture
from support.waits import HANG_GUARD_SECONDS


class FolderTrash:
    """A Trash that is a folder of the test's own; it reports where each item went."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def trash(self, path: Path) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        moved = self.folder / path.name
        shutil.move(path, moved)
        return moved


def now() -> datetime:
    return datetime.now(UTC)


class FilePlace:
    """A temp home with a data dir, a workspace, ~/notes and ~/.ssh, and the tools over it."""

    def __init__(self, root: Path, trasher: Trasher | None, journal: UndoJournal | None) -> None:
        self.root = root
        self.home = root / "home"
        self.data = self.home / "Library" / "Application Support" / "Max"
        self.workspace = self.home / "Max"
        self.notes = self.home / "notes"
        for folder in (self.data, self.notes, self.home / ".ssh"):
            folder.mkdir(parents=True, exist_ok=True)
        self.policy = PolicyFixture(self.data, 3)
        self.trash_folder = root / "trash"
        self.journal = journal or UndoJournal(self.data / JOURNAL_DIR_NAME, now)
        self.trasher = trasher or FolderTrash(self.trash_folder)
        self.tools = self.tools_with(FileAccess(2, ACCESS_TIMEOUT_SECONDS, self.home))

    def protected(self) -> ProtectedPaths:
        return ProtectedPaths(None, None, (), self.root / "engine", None)

    def tools_with(self, access: FileAccess) -> FileTools:
        database = self.policy.settings.database_path
        return FileTools(
            self.policy.gate,
            Places(self.home, self.data, self.workspace, self.protected()),
            ConversationTaintStore(database),
            FileTaintStore(database),
            self.journal,
            self.trasher,
            access,
        )

    def run(self, mode: ApprovalMode) -> RunContext:
        return self.policy.run(mode)

    def tainted_run(self, mode: ApprovalMode) -> RunContext:
        """A run whose conversation has already read outside content."""
        plain = self.policy.run(mode)
        ConversationTaintStore(self.policy.settings.database_path).mark_run(plain.run_id)
        return RunContext(plain.run_id, mode, None, plain.conversation_id, ConversationTaint(True))

    def handler(self, tools: FileTools, tool: str) -> Handler:
        return {
            "file_read": tools.read,
            "file_list": tools.list_entries,
            "file_write": tools.write,
            "file_edit": tools.edit,
            "file_trash": tools.trash,
            "file_undo": tools.undo,
            "office_file": tools.office,
        }[tool]

    def call(self, run: RunContext, tool: str, arguments: JsonObject) -> ToolResult:
        return guarded(self.handler(self.tools, tool)(run, arguments))

    def is_tainted(self, run: RunContext) -> bool:
        """Whether the run's conversation is stored as tainted."""
        database = self.policy.settings.database_path
        conversation = _conversation_of(database, run.run_id)
        return ConversationTaintStore(database).is_tainted(conversation)


def _conversation_of(database: Path, run_id: str) -> str:
    with sqlite3.connect(database) as connection:
        row = connection.execute("SELECT conversation_id FROM runs WHERE id = ?", (run_id,))
        found = row.fetchone()
    assert found is not None
    return str(found[0])


def guarded(work: Awaitable[ToolResult]) -> ToolResult:
    async def run() -> ToolResult:
        async with asyncio.timeout(HANG_GUARD_SECONDS):
            return await work

    return asyncio.run(run())
