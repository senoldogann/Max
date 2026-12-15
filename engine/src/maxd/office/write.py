"""Making a Word, Excel or PowerPoint file from a spec, and adding to one.

Each function takes a spec and returns the bytes of a whole package, so the
file tools write it as any other file: through the path checks, the approval
gate and the undo journal. A file is made with its library's own default
template, so it opens in Word, Excel and PowerPoint without a repair.
"""

import io
from typing import cast

import docx
import openpyxl
import pptx
from docx.document import Document as WordDocument
from docx.table import Table as WordTable
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet
from pptx.presentation import Presentation as SlideDeck
from pptx.shapes.autoshape import Shape
from pptx.util import Pt

from maxd.office.specs import (
    CellValue,
    DocumentSpec,
    ParagraphSpec,
    PresentationSpec,
    SheetSpec,
    SlideSpec,
    TableSpec,
    WorkbookSpec,
)

#: The layout of a slide with a title and a body, and of one with a title only.
_TITLE_AND_BODY: int = 1
_TITLE_ONLY: int = 5


def _add_paragraph(document: WordDocument, paragraph: ParagraphSpec) -> None:
    if paragraph.heading is not None:
        document.add_heading(paragraph.text, level=paragraph.heading)
    elif paragraph.bullet:
        document.add_paragraph(paragraph.text, style="List Bullet")
    else:
        document.add_paragraph(paragraph.text)


def _add_table(document: WordDocument, table: TableSpec) -> None:
    columns: int = max(len(row) for row in table.rows)
    made: WordTable = document.add_table(rows=len(table.rows), cols=columns)
    made.style = "Table Grid"
    for row_number, row in enumerate(table.rows):
        for column, value in enumerate(row):
            cell = made.cell(row_number, column)
            cell.text = value
            if table.header and row_number == 0:
                for run in cell.paragraphs[0].runs:
                    run.bold = True


def _add_document(document: WordDocument, spec: DocumentSpec) -> None:
    if spec.title:
        document.add_heading(spec.title, level=0)
    for paragraph in spec.paragraphs:
        _add_paragraph(document, paragraph)
    for table in spec.tables:
        _add_table(document, table)


def _document_bytes(document: WordDocument) -> bytes:
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def create_document(spec: DocumentSpec) -> bytes:
    """A new Word document holding ``spec``."""
    document = docx.Document()
    _add_document(document, spec)
    return _document_bytes(document)


def append_document(data: bytes, spec: DocumentSpec) -> bytes:
    """``data``, a Word document, with ``spec`` added after its last block."""
    document = docx.Document(io.BytesIO(data))
    _add_document(document, spec)
    return _document_bytes(document)


def _write_rows(sheet: Worksheet, rows: list[list[CellValue]], start: int) -> None:
    for offset, row in enumerate(rows):
        for column, value in enumerate(row, start=1):
            if value is not None:
                sheet.cell(row=start + offset, column=column, value=value)


def _sheet_start(sheet: Worksheet) -> int:
    """The first empty row of ``sheet``: 1 for an empty sheet."""
    if sheet.max_row == 1 and sheet.cell(row=1, column=1).value is None:
        return 1
    return sheet.max_row + 1


def _add_sheet(workbook: Workbook, spec: SheetSpec) -> None:
    if spec.title in workbook.sheetnames:
        sheet = workbook[spec.title]
    else:
        sheet = workbook.create_sheet(title=spec.title)
    _write_rows(sheet, [list(row) for row in spec.rows], _sheet_start(sheet))


def _workbook_bytes(workbook: Workbook) -> bytes:
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def create_workbook(spec: WorkbookSpec) -> bytes:
    """A new Excel workbook holding ``spec``; its first sheet is the one Excel opens."""
    workbook = openpyxl.Workbook()
    first = cast(Worksheet, workbook.active)
    first.title = spec.sheets[0].title
    _write_rows(first, [list(row) for row in spec.sheets[0].rows], 1)
    for sheet in spec.sheets[1:]:
        _add_sheet(workbook, sheet)
    return _workbook_bytes(workbook)


def append_workbook(data: bytes, spec: WorkbookSpec, keep_vba: bool = False) -> bytes:
    """``data``, an Excel workbook, with each sheet of ``spec`` added to the sheet of its
    title, or made as a new sheet, below its last row."""
    workbook = openpyxl.load_workbook(io.BytesIO(data), keep_vba=keep_vba)
    for sheet in spec.sheets:
        _add_sheet(workbook, sheet)
    return _workbook_bytes(workbook)


def _add_slide(deck: SlideDeck, spec: SlideSpec) -> None:
    layout = deck.slide_layouts[_TITLE_AND_BODY if spec.bullets else _TITLE_ONLY]
    slide = deck.slides.add_slide(layout)
    title = slide.shapes.title
    if title is not None and spec.title:
        title.text = spec.title
    if spec.bullets:
        body = cast(Shape, slide.placeholders[1]).text_frame
        body.text = spec.bullets[0]
        body.paragraphs[0].font.size = Pt(18)
        for bullet in spec.bullets[1:]:
            paragraph = body.add_paragraph()
            paragraph.text = bullet
            paragraph.font.size = Pt(18)
    if spec.notes:
        notes = slide.notes_slide.notes_text_frame
        if notes is not None:
            notes.text = spec.notes


def _deck_bytes(deck: SlideDeck) -> bytes:
    buffer = io.BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def create_presentation(spec: PresentationSpec) -> bytes:
    """A new PowerPoint presentation holding ``spec``."""
    deck = pptx.Presentation()
    for slide in spec.slides:
        _add_slide(deck, slide)
    return _deck_bytes(deck)


def append_presentation(data: bytes, spec: PresentationSpec) -> bytes:
    """``data``, a PowerPoint presentation, with ``spec``'s slides added after its last."""
    deck = pptx.Presentation(io.BytesIO(data))
    for slide in spec.slides:
        _add_slide(deck, slide)
    return _deck_bytes(deck)
