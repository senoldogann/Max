"""Reading a Word, Excel or PowerPoint file into text for the model.

The text keeps what the file says, not its look: a document's headings,
paragraphs and tables, a workbook's sheets, cells and formulas with the
values Excel last worked out, and a presentation's slides, their text and
their notes. A file is read through the file tools' held folder and regular
file check, so a link, a pipe or a shared file is refused as any other read.
"""

import io
import os
from pathlib import Path
from typing import cast

import docx
import openpyxl
import pptx
from docx.document import Document as WordDocument
from docx.text.paragraph import Paragraph
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from pptx.shapes.autoshape import Shape
from pptx.shapes.base import BaseShape
from pptx.shapes.graphfrm import GraphicFrame
from pptx.slide import Slide

from maxd.files.changes import FileToolError
from maxd.files.held import held_folder, open_regular
from maxd.files.marks import identity_of
from maxd.files.operations import Looked
from maxd.office.package import (
    MAX_PACKAGE_BYTES,
    OfficeKind,
    kind_name,
    office_kind,
    package_problem,
    unreadable_office_file,
)

#: The most text one read shows; a longer file is cut with a marker.
MAX_TEXT_CHARS: int = 40_000
#: The most cells one workbook read shows, and the most places one cell shows.
MAX_CELLS: int = 100_000
MAX_PLACES: int = 50
_CUT: str = "\n\n[The rest of the file is not shown. Read it in another program.]"


class OfficeError(FileToolError):
    """A file that cannot be read as the Office file its name says it is."""


def _cut(text: str) -> str:
    if len(text) <= MAX_TEXT_CHARS:
        return text
    return text[:MAX_TEXT_CHARS].rstrip() + _CUT


def _heading_level(style: str) -> int | None:
    """The level of a heading style ("Heading 2"), or ``None`` for any other style."""
    if not style.startswith("Heading "):
        return None
    level = style.removeprefix("Heading ").strip()
    return int(level) if level.isdigit() and 1 <= int(level) <= 6 else None


def _table_lines(rows: list[list[str]]) -> list[str]:
    """A table as lines of cells, a header row underlined with dashes."""
    lines: list[str] = []
    for number, row in enumerate(rows):
        lines.append(" | ".join(cell.strip() for cell in row))
        if number == 0 and len(rows) > 1:
            lines.append(" | ".join("---" for _ in row))
    return lines


def _document_text(data: bytes) -> str:
    document: WordDocument = docx.Document(io.BytesIO(data))
    blocks: list[str] = []
    for block in document.iter_inner_content():
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style = (block.style.name or "") if block.style is not None else ""
            level = _heading_level(style)
            if level is not None:
                blocks.append(f"{'#' * level} {text}")
            elif "List" in style:
                blocks.append(f"- {text}")
            else:
                blocks.append(text)
        else:
            rows = [[cell.text for cell in row.cells] for row in block.rows]
            if rows:
                blocks.append("\n".join(_table_lines(rows)))
    return "\n\n".join(blocks)


def _cell_text(formula: object, value: object) -> str:
    """One cell: its value, or its formula and the value Excel last worked out."""
    if isinstance(formula, str) and formula.startswith("="):
        if value is None:
            return f"{formula} (not worked out yet)"
        return f"{formula} → {value}"
    if formula is None:
        return ""
    return str(formula)


def _row_line(row_number: int, formulas: tuple[object, ...], values: tuple[object, ...]) -> str:
    places: list[str] = []
    for column, (formula, value) in enumerate(zip(formulas, values, strict=False), start=1):
        text = _cell_text(formula, value)
        if text:
            places.append(f"{get_column_letter(column)}{row_number}: {text}")
    return " | ".join(places[:MAX_PLACES])


def _sheet_text(sheet: Worksheet, values: Worksheet, cells: int) -> tuple[list[str], int]:
    lines: list[str] = [f"## Sheet: {sheet.title}"]
    rows = zip(sheet.iter_rows(values_only=True), values.iter_rows(values_only=True), strict=False)
    for number, (formulas, worked) in enumerate(rows, start=1):
        if cells >= MAX_CELLS:
            lines.append(f"[The rest of the sheet is not shown after {MAX_CELLS} cells.]")
            break
        cells += sum(1 for cell in formulas if cell is not None)
        line = _row_line(number, formulas, worked)
        if line:
            lines.append(line)
    return lines, cells


def _workbook_text(data: bytes) -> str:
    formulas = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False)
    values = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        blocks: list[str] = []
        cells = 0
        for sheet, worked in zip(formulas.worksheets, values.worksheets, strict=False):
            sheet.reset_dimensions()
            worked.reset_dimensions()
            lines, cells = _sheet_text(sheet, worked, cells)
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)
    finally:
        formulas.close()
        values.close()


def _shape_lines(shape: BaseShape) -> list[str]:
    if isinstance(shape, GraphicFrame) and shape.has_table:
        rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
        return _table_lines(rows) if rows else []
    if shape.has_text_frame:
        frame = cast(Shape, shape).text_frame
        return [paragraph.text.strip() for paragraph in frame.paragraphs if paragraph.text.strip()]
    return []


def _slide_text(slide: Slide, number: int) -> list[str]:
    title = slide.shapes.title
    heading = title.text.strip() if title is not None else ""
    lines: list[str] = [f"## Slide {number}" + (f": {heading}" if heading else "")]
    for shape in slide.shapes:
        if title is not None and shape.shape_id == title.shape_id:
            continue
        lines.extend(_shape_lines(shape))
    if slide.has_notes_slide:
        frame = slide.notes_slide.notes_text_frame
        notes = frame.text.strip() if frame is not None else ""
        if notes:
            lines.append(f"Notes: {notes}")
    return lines


def _presentation_text(data: bytes) -> str:
    deck = pptx.Presentation(io.BytesIO(data))
    blocks: list[str] = []
    for number, slide in enumerate(deck.slides, start=1):
        blocks.append("\n".join(_slide_text(slide, number)))
    return "\n\n".join(blocks)


def office_text(kind: OfficeKind, data: bytes) -> str:
    """The text of the Office file ``data``, cut to what one read shows."""
    try:
        if kind == "document":
            text = _document_text(data)
        elif kind == "workbook":
            text = _workbook_text(data)
        else:
            text = _presentation_text(data)
    except (KeyError, ValueError, OSError) as error:
        raise OfficeError(f"The {kind_name(kind)} cannot be read: {error}") from error
    if not text.strip():
        return f"The {kind_name(kind)} has no text."
    return _cut(text)


def read_office_file(path: Path) -> Looked:
    """The text of the Office file at ``path``, and the file it read."""
    folder = held_folder(path.parent)
    try:
        descriptor = open_regular(folder, path.name)
    finally:
        os.close(folder)
    with os.fdopen(descriptor, "rb") as handle:
        status = os.fstat(handle.fileno())
        data = handle.read(MAX_PACKAGE_BYTES + 1)
    if len(data) > MAX_PACKAGE_BYTES:
        raise OfficeError(f"{path} is larger than Max reads of one file.")
    kind = office_kind(path.name, data[:4])
    if kind is None:
        reason = unreadable_office_file(path.name, data[:8])
        if reason is not None:
            raise OfficeError(f"{path} cannot be read: {reason}.")
        raise OfficeError(f"{path} is not a Word, Excel or PowerPoint file.")
    problem = package_problem(kind, data)
    if problem is not None:
        raise OfficeError(f"The {kind_name(kind)} cannot be read: {problem}.")
    return Looked(office_text(kind, data), (identity_of(status),))
