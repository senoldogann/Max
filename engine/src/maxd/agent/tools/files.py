"""``file_read``, ``file_list``, ``file_write``, ``file_edit``, ``file_trash``, ``file_undo``.

The design is docs/architecture/hands.md, "File tools" (task 322). Every
call resolves and classifies its path before the gate
(:mod:`maxd.agent.tools.file_steps`). The Max workspace (``~/Max``) is free;
a read, a list, an edit or an undo elsewhere taints the conversation; a
write, edit or undo elsewhere is ``run_commands`` and its card shows what it
writes; a move to the Trash is ``delete``. There is no hard delete. A file a
tainted conversation wrote in the workspace is marked, and reading it taints
in turn (:mod:`maxd.store.file_taint`). All disk work runs on the file
tools' own pool under a timeout (:mod:`maxd.files.access`).

Results carry paths and counts. A read's text is fenced as data.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from secrets import token_hex

from pydantic import ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.file_specs import file_specs
from maxd.agent.tools.file_steps import (
    EXPECTED_ERRORS,
    REFUSED,
    FileEditArgs,
    FilePathArgs,
    FileReadArgs,
    FileWriteArgs,
    Place,
    Places,
    failure,
    refusal,
    taint_run,
)
from maxd.agent.tools.gate import Gate, ToolTarget
from maxd.agent.tools.registry import Handler, JsonObject, ToolRegistry, ToolResult
from maxd.agent.tools.taint import WITHHELD
from maxd.files import categories as actions
from maxd.files.access import FileAccess
from maxd.files.changes import (
    Preview,
    edit_file,
    preview_edit,
    preview_transform,
    preview_undo,
    preview_write,
    transform_file,
    undo_file,
    write_file,
)
from maxd.files.guard import CallGuard
from maxd.files.journal import JOURNAL_DIR_NAME, UndoJournal
from maxd.files.marks import CallMarks
from maxd.files.operations import Looked, list_folder, read_text, trash_item
from maxd.files.paths import WORKSPACE_DIR_NAME, PathRefused
from maxd.files.refused import ProtectedPaths
from maxd.files.text import fenced
from maxd.files.trash import MacTrash, Trasher
from maxd.store.conversation_taint import ConversationTaintStore
from maxd.store.file_taint import FileTaintStore

_DENIED = "File access denied."


def _write_action(place: Place) -> str:
    return actions.WRITE_WORKSPACE if place.kind == "workspace" else actions.WRITE_OUTSIDE


class FileTools:
    """The file tools over one home, data dir and workspace."""

    def __init__(
        self,
        gate: Gate,
        places: Places,
        taint_store: ConversationTaintStore,
        file_taint: FileTaintStore,
        journal: UndoJournal,
        trasher: Trasher,
        access: FileAccess,
    ) -> None:
        self._gate = gate
        self._places = places
        self._taint_store = taint_store
        self._file_taint = file_taint
        self._journal = journal
        self._trasher = trasher
        self._access = access

    @classmethod
    def on_this_mac(
        cls, gate: Gate, home: Path, data_dir: Path, database: Path, protected: ProtectedPaths
    ) -> "FileTools":
        places = Places(home, data_dir, home / WORKSPACE_DIR_NAME, protected)
        journal = UndoJournal(data_dir / JOURNAL_DIR_NAME, lambda: datetime.now(UTC))
        return cls(
            gate,
            places,
            ConversationTaintStore(database),
            FileTaintStore(database),
            journal,
            MacTrash(),
            FileAccess.on_this_mac(home),
        )

    def registry(self) -> ToolRegistry:
        handlers: dict[str, Handler] = {
            "file_read": self.read,
            "file_list": self.list_entries,
            "file_write": self.write,
            "file_edit": self.edit,
            "file_trash": self.trash,
            "file_undo": self.undo,
        }
        return ToolRegistry(tuple((spec, handlers[spec.name]) for spec in file_specs()))

    async def _run[T](self, work: Callable[[CallGuard], T], path: Path) -> T | ToolResult:
        try:
            return await self._access.run(work, path)
        except EXPECTED_ERRORS as error:
            return failure(error, path)

    async def _locate(self, raw: str, changes: bool) -> Place | ToolResult:
        try:
            place = await self._access.run(
                lambda _: self._places.place(raw), self._places.named(raw)
            )
        except PathRefused as error:
            return ToolResult(f"{raw}: {error}.", True)
        except EXPECTED_ERRORS as error:
            return failure(error, Path(raw))
        return refusal(place, changes) or place

    async def _allowed(
        self, run: RunContext, tool: str, place: Place, action: str, preview: Preview | None
    ) -> ToolResult | None:
        """None once the gate allows the call, or the result that refuses it."""
        review = preview.review if preview is not None else None
        target = ToolTarget("", action, name=str(place.path), file_review=review)
        decision = await self._gate.check(run, tool, target)
        if reason := decision.refusal(_DENIED):
            return ToolResult(reason, True)
        return None

    def _marks(self, run: RunContext, place: Place) -> CallMarks:
        return CallMarks(
            self._file_taint, place.path, place.kind == "workspace", run.taint.is_set()
        )

    async def _settled(
        self, run: RunContext, tool: str, marks: CallMarks, result: ToolResult
    ) -> ToolResult:
        """``result``, once the conversation is marked when the call opened a marked file."""
        if marks.touched and not await taint_run(self._taint_store, run, tool):
            return ToolResult(WITHHELD, True)
        return result

    async def _outside_first(self, run: RunContext, tool: str, place: Place) -> bool:
        """Taint before text from outside the workspace can enter; False when it cannot."""
        return place.kind == "workspace" or await taint_run(self._taint_store, run, tool)

    async def look(
        self, run: RunContext, tool: str, raw: str, work: Callable[[Path], Looked]
    ) -> ToolResult:
        """A read of one file or folder through the path checks, the gate and the marks.

        The office tools read through here too, so a Word, Excel or PowerPoint
        file is refused, gated and marked as any other read.
        """
        place = await self._locate(raw, False)
        if isinstance(place, ToolResult):
            return place
        action = actions.LIST if tool == "file_list" else actions.READ
        if denied := await self._allowed(run, tool, place, action, None):
            return denied
        if not await self._outside_first(run, tool, place):
            return ToolResult(WITHHELD, True)
        marks = self._marks(run, place)

        def look(_: CallGuard) -> Looked:
            looked = work(place.path)
            marks.marked(looked.files)
            return looked

        found = await self._run(look, place.path)
        if isinstance(found, ToolResult):
            return await self._settled(run, tool, marks, found)
        text = f"{place.path}\n{fenced(found.text, token_hex(8))}"
        return await self._settled(run, tool, marks, ToolResult(text, False))

    async def read(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = FileReadArgs.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give file_read a path, and an offset of 1 or more.", True)
        offset = request.offset
        return await self.look(run, "file_read", request.path, lambda p: read_text(p, offset))

    async def list_entries(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = FilePathArgs.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give file_list the path of a folder.", True)
        return await self.look(run, "file_list", request.path, list_folder)

    async def _preview(
        self, place: Place, build: Callable[[], Preview]
    ) -> Preview | ToolResult | None:
        """The card's review of a change outside the workspace; None in the workspace."""
        if place.kind == "workspace":
            return None
        return await self._run(lambda _: build(), place.path)

    async def write(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = FileWriteArgs.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give file_write a path and the whole content as text.", True)
        place = await self._locate(request.path, True)
        if isinstance(place, ToolResult):
            return place
        data = request.content.encode("utf-8")
        preview = await self._preview(place, lambda: preview_write(place.path, data))
        if isinstance(preview, ToolResult):
            return preview
        if denied := await self._allowed(run, "file_write", place, _write_action(place), preview):
            return denied
        marks = self._marks(run, place)
        expected = preview.expected if preview is not None else None
        created = await self._run(
            lambda guard: write_file(place.path, data, self._journal, guard, marks, expected),
            place.path,
        )
        if isinstance(created, ToolResult):
            return created
        if created:
            return ToolResult(f"Created {place.path} ({len(data)} bytes).", False)
        return ToolResult(
            f"Replaced {place.path} ({len(data)} bytes); file_undo puts the old content "
            "back for 24 hours.",
            False,
        )

    async def change_bytes(
        self, run: RunContext, tool: str, raw: str, transform: Callable[[bytes | None], bytes]
    ) -> ToolResult:
        """A binary change: ``transform`` makes the new bytes from the old (None for no file).

        The path is checked and classified as a write, the card outside the
        workspace shows the change's sizes, and the old bytes are journaled so
        ``file_undo`` puts them back. The office tools write through here.
        """
        place = await self._locate(raw, True)
        if isinstance(place, ToolResult):
            return place
        preview = await self._preview(place, lambda: preview_transform(place.path, transform))
        if isinstance(preview, ToolResult):
            return preview
        if denied := await self._allowed(run, tool, place, _write_action(place), preview):
            return denied
        marks = self._marks(run, place)
        expected = preview.expected if preview is not None else None
        done = await self._run(
            lambda guard: transform_file(
                place.path, transform, self._journal, guard, marks, expected
            ),
            place.path,
        )
        if isinstance(done, ToolResult):
            return done
        return ToolResult(done, False)

    async def _change(
        self,
        run: RunContext,
        tool: str,
        raw: str,
        build: Callable[[Place], Callable[[], Preview]],
        work: Callable[[Place, CallMarks, Preview | None], Callable[[CallGuard], str]],
    ) -> ToolResult:
        """An edit or an undo. Outside the workspace its card shows the diff, and the
        conversation is tainted before any result that depends on the file's text
        (a refused edit, the change itself) reaches it. The card's own read of the
        file goes to the owner only, so the gate decides on the untainted run."""
        place = await self._locate(raw, True)
        if isinstance(place, ToolResult):
            return place
        preview = await self._preview(place, build(place))
        if isinstance(preview, ToolResult):
            if not await self._outside_first(run, tool, place):
                return ToolResult(WITHHELD, True)
            return preview
        if denied := await self._allowed(run, tool, place, _write_action(place), preview):
            return denied
        if not await self._outside_first(run, tool, place):
            return ToolResult(WITHHELD, True)
        marks = self._marks(run, place)
        done = await self._run(work(place, marks, preview), place.path)
        result = done if isinstance(done, ToolResult) else ToolResult(done, False)
        return await self._settled(run, tool, marks, result)

    async def edit(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = FileEditArgs.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give file_edit a path, the exact old text and the new text.", True)
        change = (request.old, request.new, request.replace_all)

        def work(
            place: Place, marks: CallMarks, preview: Preview | None
        ) -> Callable[[CallGuard], str]:
            expected = preview.expected if preview is not None else None

            def edit(guard: CallGuard) -> str:
                count = edit_file(place.path, change, self._journal, guard, marks, expected)
                return (
                    f"Edited {place.path}: replaced {count} occurrence(s). file_undo puts it "
                    "back for 24 hours."
                )

            return edit

        return await self._change(
            run,
            "file_edit",
            request.path,
            lambda place: lambda: preview_edit(place.path, *change),
            work,
        )

    async def undo(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = FilePathArgs.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give file_undo the path of the file to put back.", True)

        def work(
            place: Place, marks: CallMarks, preview: Preview | None
        ) -> Callable[[CallGuard], str]:
            expected = preview.expected if preview is not None else None

            def undo(guard: CallGuard) -> str:
                size = undo_file(place.path, self._journal, guard, marks, expected)
                return f"Put back {place.path} ({size} bytes)."

            return undo

        return await self._change(
            run,
            "file_undo",
            request.path,
            lambda place: lambda: preview_undo(place.path, self._journal),
            work,
        )

    async def trash(self, run: RunContext, arguments: JsonObject) -> ToolResult:
        try:
            request = FilePathArgs.model_validate(arguments)
        except ValidationError:
            return ToolResult("Give file_trash the path to move to the Trash.", True)
        place = await self._locate(request.path, True)
        if isinstance(place, ToolResult):
            return place
        if place.keeps:
            return ToolResult(REFUSED.format(path=place.path), True)
        if denied := await self._allowed(run, "file_trash", place, actions.TRASH, None):
            return denied
        moved = await self._run(
            lambda guard: trash_item(place.path, self._trasher, guard), place.path
        )
        if isinstance(moved, ToolResult):
            return moved
        return ToolResult(f"Moved {place.path} to the Trash.", False)
