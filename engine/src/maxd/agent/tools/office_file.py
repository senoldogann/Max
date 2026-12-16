"""``office_file``: create and edit Word, Excel and PowerPoint files (task 865).

One tool over :mod:`maxd.files.office`, through the file tools' own path:
the same resolved place, refused roots, gate, undo journal and taint marks
as ``file_edit`` (:meth:`FileTools._change`). The action must fit the path's
suffix and carry only its own fields; anything else is refused before the
gate, naming what fits. Outside the workspace the owner's card shows the
requested content as text, never a binary diff.
"""

import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from secrets import token_hex

from pydantic import ValidationError

from maxd.agent.run_context import RunContext
from maxd.agent.tools.file_steps import OfficeFileArgs, Place
from maxd.agent.tools.registry import JsonObject, ToolResult
from maxd.files import office
from maxd.files.changes import Preview, Transform, preview_transform, transform_file
from maxd.files.guard import CallGuard
from maxd.files.journal import UndoJournal
from maxd.files.marks import CallMarks
from maxd.files.office import OfficeError
from maxd.rich_office import OfficeAction, office_file_item

#: ``FileTools._change``: the gate, taint and journal path an edit takes.
type Change = Callable[
    [
        RunContext,
        str,
        str,
        Callable[[Place], Callable[[], Preview]],
        Callable[[Place, CallMarks, Preview | None], Callable[[CallGuard], str]],
    ],
    Awaitable[ToolResult],
]

_LOG = logging.getLogger(__name__)

#: Which content field each suffix's create and append take.
_CONTENT = {".docx": "word", ".xlsx": "excel", ".pptx": "powerpoint"}
_FIELDS = ("word", "excel", "powerpoint", "cells", "sheet", "old", "new")


def _only(request: OfficeFileArgs, allowed: tuple[str, ...]) -> None:
    extra = [name for name in _FIELDS if name not in allowed and getattr(request, name) is not None]
    if extra:
        raise OfficeError(
            f"office_file {request.action} does not take {', '.join(extra)}; "
            f"it takes {', '.join(allowed) or 'no content field'}."
        )


def _word_text(content: office.WordContent) -> str:
    lines = [content.title] if content.title else []
    return "\n".join([*lines, *(block.text for block in content.blocks)])


def _excel_text(content: office.ExcelContent) -> str:
    return "\n".join(
        f"{sheet.name}: {row}" for sheet in content.sheets for row in sheet.rows
    ) or ", ".join(sheet.name for sheet in content.sheets)


def _powerpoint_text(content: office.PowerPointContent) -> str:
    lines = [content.title] if content.title else []
    for slide in content.slides:
        lines += [slide.title, *slide.bullets]
    return "\n".join(lines)


def _plan(request: OfficeFileArgs) -> tuple[Transform, bool, str, str]:
    """The transform, whether it creates, the card's text and the verb."""
    suffix = Path(request.path).suffix.lower()
    if suffix not in office.OFFICE_SUFFIXES:
        raise OfficeError(f"{request.path} is not a .docx, .xlsx or .pptx file.")
    action = request.action
    if action in ("create", "append"):
        if action == "append" and suffix == ".xlsx":
            raise OfficeError("office_file append does not fit .xlsx; use append_rows.")
        _only(request, (_CONTENT[suffix],))
        verb = "Created" if action == "create" else "Appended to"
        make: Callable[[bytes | None], bytes]
        if suffix == ".docx":
            word = request.word
            if word is None:
                raise OfficeError(f"office_file {action} on .docx takes word.")
            make = (
                (lambda _: office.create_word(word))
                if action == "create"
                else (lambda data: office.append_word(_held(data), word))
            )
            return _done(suffix, make), action == "create", _word_text(word), verb
        if suffix == ".xlsx":
            excel = request.excel
            if excel is None:
                raise OfficeError("office_file create on .xlsx takes excel.")
            make = lambda _: office.create_excel(excel)  # noqa: E731
            return _done(suffix, make), True, _excel_text(excel), verb
        powerpoint = request.powerpoint
        if powerpoint is None:
            raise OfficeError(f"office_file {action} on .pptx takes powerpoint.")
        make = (
            (lambda _: office.create_powerpoint(powerpoint))
            if action == "create"
            else (lambda data: office.append_powerpoint(_held(data), powerpoint))
        )
        return _done(suffix, make), action == "create", _powerpoint_text(powerpoint), verb
    if action == "replace_text":
        if suffix == ".xlsx":
            raise OfficeError("office_file replace_text does not fit .xlsx; use set_cells.")
        _only(request, ("old", "new"))
        if request.old is None or request.new is None:
            raise OfficeError("office_file replace_text takes old and new.")
        old, new, every = request.old, request.new, request.replace_all
        replace = office.replace_word_text if suffix == ".docx" else office.replace_powerpoint_text

        def build(data: bytes | None) -> tuple[bytes, str]:
            made, count = replace(_held(data), old, new, every)
            return made, f"replaced {count} occurrence(s); {office.describe_office(suffix, made)}"

        return build, False, f"Replace {old!r} with {new!r}", "Edited"
    if suffix != ".xlsx":
        raise OfficeError(f"office_file {action} fits .xlsx only.")
    if action == "set_cells":
        _only(request, ("cells",))
        if not request.cells:
            raise OfficeError("office_file set_cells takes cells: sheet, cell and value each.")
        cells = request.cells
        text = "\n".join(f"{edit.sheet}!{edit.cell} = {edit.value!r}" for edit in cells)
        cells_make: Callable[[bytes | None], bytes] = lambda data: office.edit_excel_cells(  # noqa: E731
            _held(data), cells
        )
        return _done(suffix, cells_make), False, text, "Edited"
    _only(request, ("sheet",))
    if request.sheet is None:
        raise OfficeError("office_file append_rows takes sheet: a name and rows.")
    sheet = request.sheet
    text = "\n".join(f"{sheet.name}: {row}" for row in sheet.rows)
    rows_make: Callable[[bytes | None], bytes] = lambda data: office.append_excel_rows(  # noqa: E731
        _held(data), sheet
    )
    return _done(suffix, rows_make), False, text, "Appended to"


def _held(data: bytes | None) -> bytes:
    if data is None:  # transform_file refuses first; this keeps the types honest.
        raise OfficeError("that file does not exist; create it first.")
    return data


def _done(suffix: str, make: Callable[[bytes | None], bytes]) -> Transform:
    def transform(data: bytes | None) -> tuple[bytes, str]:
        made = make(data)
        return made, office.describe_office(suffix, made)

    return transform


def _check_resolved(place: Place, suffix: str) -> None:
    """The resolved place must carry the planned writer's suffix (tasks 887, 913).

    A link or alias can land on a path whose suffix is not docx/xlsx/pptx,
    or on another office suffix than the one the writer was picked from;
    both are refused before any preview or write, so the bytes written and
    the result item's format always name the same format.
    """
    if place.path.suffix.lower() != suffix:
        raise OfficeError(f"{place.path} is not a {suffix} file.")


async def office_file(
    change: Change, journal: UndoJournal, run: RunContext, arguments: JsonObject
) -> ToolResult:
    try:
        request = OfficeFileArgs.model_validate(arguments)
    except ValidationError:
        return ToolResult(
            "Give office_file a path, an action (create, append, replace_text, "
            "set_cells or append_rows) and that action's content.",
            True,
        )
    try:
        transform, create, review_text, verb = _plan(request)
    except OfficeError as error:
        return ToolResult(str(error), True)
    suffix = Path(request.path).suffix.lower()
    done: list[tuple[Path, str]] = []
    written: list[int] = []

    def sized(data: bytes | None) -> tuple[bytes, str]:
        made, summary = transform(data)
        written.append(len(made))
        return made, summary

    def preview(place: Place) -> Callable[[], Preview]:
        def run_preview() -> Preview:
            _check_resolved(place, suffix)
            return preview_transform(
                place.path,
                sized,
                create,
                review_text,
                lambda data: office.describe_office(suffix, data),
            )

        return run_preview

    def work(
        place: Place, marks: CallMarks, previewed: Preview | None
    ) -> Callable[[CallGuard], str]:
        expected = previewed.expected if previewed is not None else None

        def change_file(guard: CallGuard) -> str:
            _check_resolved(place, suffix)
            summary = transform_file(place.path, sized, create, journal, guard, marks, expected)
            done.append((place.path, summary))
            return (
                f"{verb} {place.path}: {summary}. file_undo puts it back for 24 hours."
                if not create
                else f"{verb} {place.path}: {summary}."
            )

        return change_file

    result = await change(run, "office_file", request.path, preview, work)
    if not result.is_error and done:
        action: OfficeAction = (
            "created" if verb == "Created" else "appended" if verb == "Appended to" else "edited"
        )
        path, summary = done[-1]
        # The size is the serialized output's byte count, not a stat of
        # the path after the write (task 887).
        size = written[-1] if written else None
        try:
            item = office_file_item(f"call_{token_hex(8)}", path, action, summary, size)
        except ValidationError as error:
            # The write is committed; a card that cannot be built must
            # never turn it into a failure.
            _LOG.warning(
                "office_file result item not presented",
                extra={"path": str(path), "action": action, "error": str(error)},
            )
        else:
            run.activity.add(item)
    return result
