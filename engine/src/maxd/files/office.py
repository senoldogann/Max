"""Create and edit Word, Excel and PowerPoint files as bytes (task 865).

Pure content in, bytes out: the file tools own paths, the gate, the refused
roots and the undo journal, and hand this module only validated content and,
for an edit, the file's current bytes. Nothing here touches the disk, so a
refused or failed call leaves the file as it was. Error texts name the
format and the problem, never the file's own text.
"""

import re
from io import BytesIO
from typing import Literal
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.document import Document as WordDocument
from openpyxl import Workbook, load_workbook
from openpyxl.workbook.workbook import Workbook as ExcelWorkbook
from openpyxl.worksheet.worksheet import Worksheet
from pptx import Presentation
from pptx.presentation import Presentation as PowerPointDeck
from pptx.shapes.autoshape import Shape
from pydantic import BaseModel, ConfigDict, Field

#: The extensions this module builds, lowercase with the dot.
OFFICE_SUFFIXES = (".docx", ".xlsx", ".pptx")

_MAX_TEXT = 100_000
_CELL_REF = re.compile(r"^[A-Za-z]{1,3}[1-9][0-9]*$")
#: Bound an existing file's zip expansion before any parser reads it.
_MAX_ZIP_MEMBERS = 4_096
_MAX_ZIP_EXPANDED = 64 * 1024 * 1024
_MAX_ZIP_MEMBER = 32 * 1024 * 1024
#: Excel's own per-cell text limit; openpyxl truncates past it silently.
_MAX_CELL_TEXT = 32_767


class OfficeError(ValueError):
    """Content or an existing file this module cannot build or edit."""


class _Content(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class WordBlock(_Content):
    """One block of a Word document."""

    kind: Literal["heading", "paragraph", "bullet"] = "paragraph"
    text: str = Field(max_length=_MAX_TEXT)
    #: Heading depth, 1 to 3; ignored for the other kinds.
    level: int = Field(default=1, ge=1, le=3)


class WordContent(_Content):
    title: str | None = Field(default=None, max_length=1_000)
    blocks: list[WordBlock] = Field(default_factory=list, max_length=2_000)


type CellValue = str | int | float | bool | None


class SheetContent(_Content):
    name: str = Field(min_length=1, max_length=31)
    rows: list[list[CellValue]] = Field(default_factory=list, max_length=10_000)


class ExcelContent(_Content):
    sheets: list[SheetContent] = Field(min_length=1, max_length=64)


class CellEdit(_Content):
    """One cell of an existing workbook, set to a new value."""

    sheet: str = Field(min_length=1, max_length=31)
    #: A cell reference such as ``B3``.
    cell: str = Field(min_length=2, max_length=10)
    value: CellValue = None


class SlideContent(_Content):
    title: str = Field(max_length=1_000)
    bullets: list[str] = Field(default_factory=list, max_length=100)


class PowerPointContent(_Content):
    title: str | None = Field(default=None, max_length=1_000)
    slides: list[SlideContent] = Field(default_factory=list, max_length=500)


def _check_zip(data: bytes, label: str) -> None:
    """Refuse ``data`` over the zip budget; stream-count parts, headers can lie."""
    try:
        archive = ZipFile(BytesIO(data))
    except BadZipFile as error:
        raise OfficeError(f"that file is not a readable {label}") from error
    with archive:
        infos = archive.infolist()
        if len(infos) > _MAX_ZIP_MEMBERS:
            raise OfficeError(f"that {label} has too many parts to open safely")
        if sum(info.file_size for info in infos) > _MAX_ZIP_EXPANDED or any(
            info.file_size > _MAX_ZIP_MEMBER for info in infos
        ):
            raise OfficeError(f"that {label} expands past the size limit for opening it")
        total = 0
        for info in infos:
            member = 0
            try:
                with archive.open(info) as part:
                    while chunk := part.read(64 * 1024):
                        member += len(chunk)
                        total += len(chunk)
                        if member > _MAX_ZIP_MEMBER or total > _MAX_ZIP_EXPANDED:
                            raise OfficeError(
                                f"that {label} expands past the size limit for opening it"
                            )
            except OfficeError:
                raise
            except Exception as error:  # corrupt part, unsupported compression
                raise OfficeError(f"that file is not a readable {label}") from error


def _save_word(document: WordDocument) -> bytes:
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _open_word(data: bytes) -> WordDocument:
    _check_zip(data, "Word document (.docx)")
    try:
        return Document(BytesIO(data))
    except Exception as error:  # python-docx raises several unrelated types
        raise OfficeError("that file is not a readable Word document (.docx)") from error


def _add_blocks(document: WordDocument, content: WordContent) -> None:
    if content.title:
        document.add_heading(content.title, level=0)
    for block in content.blocks:
        if block.kind == "heading":
            document.add_heading(block.text, level=block.level)
        elif block.kind == "bullet":
            document.add_paragraph(block.text, style="List Bullet")
        else:
            document.add_paragraph(block.text)


def create_word(content: WordContent) -> bytes:
    document = Document()
    _add_blocks(document, content)
    return _save_word(document)


def append_word(data: bytes, content: WordContent) -> bytes:
    """``data`` with ``content``'s blocks added at the end."""
    document = _open_word(data)
    _add_blocks(document, content)
    return _save_word(document)


def replace_word_text(data: bytes, old: str, new: str, replace_all: bool) -> tuple[bytes, int]:
    """Replace ``old`` in paragraph text; the count of paragraphs changed.

    A paragraph that matches keeps its first run's formatting and loses the
    rest, so the replacement is one run. Text split across paragraphs, in
    tables, headers or footers is not reached.
    """
    if not old:
        raise OfficeError("the text to replace must not be empty")
    document = _open_word(data)
    matching = [paragraph for paragraph in document.paragraphs if old in paragraph.text]
    if not matching:
        raise OfficeError("that text is not in the document's paragraphs")
    if not replace_all and len(matching) > 1:
        raise OfficeError(
            f"the text occurs in {len(matching)} paragraphs; add surrounding text to "
            "make it unique, or set replace_all"
        )
    for paragraph in matching:
        if not replace_all and paragraph.text.count(old) > 1:
            raise OfficeError(
                "the text occurs more than once in one paragraph; add surrounding "
                "text to make it unique, or set replace_all"
            )
        if paragraph.hyperlinks:
            # Runs exclude hyperlink text; replacing the whole paragraph
            # would duplicate the link text. Only a match inside plain runs
            # can be replaced, in place.
            if sum(run.text.count(old) for run in paragraph.runs) != paragraph.text.count(old):
                raise OfficeError(
                    "the text crosses a hyperlink in that paragraph; replace text "
                    "outside the link, or edit the link in Word"
                )
            for run in paragraph.runs:
                if old in run.text:
                    run.text = (
                        run.text.replace(old, new) if replace_all else run.text.replace(old, new, 1)
                    )
            continue
        text = (
            paragraph.text.replace(old, new) if replace_all else paragraph.text.replace(old, new, 1)
        )
        if paragraph.runs:
            paragraph.runs[0].text = text
            for run in paragraph.runs[1:]:
                run.text = ""
        else:
            paragraph.add_run(text)
    return _save_word(document), len(matching)


def _save_excel(workbook: ExcelWorkbook) -> bytes:
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _open_excel(data: bytes) -> ExcelWorkbook:
    _check_zip(data, "Excel workbook (.xlsx)")
    try:
        return load_workbook(BytesIO(data))
    except Exception as error:  # openpyxl raises several unrelated types
        raise OfficeError("that file is not a readable Excel workbook (.xlsx)") from error


def _check_cell_text(value: CellValue) -> None:
    if isinstance(value, str) and len(value) > _MAX_CELL_TEXT:
        raise OfficeError(
            f"a cell holds at most {_MAX_CELL_TEXT} characters of text; "
            "split the long text across cells"
        )


def _check_rows(sheet: SheetContent) -> None:
    for row in sheet.rows:
        if len(row) > 256:
            raise OfficeError(f"sheet {sheet.name!r} has a row over 256 cells")
        for value in row:
            _check_cell_text(value)


def _append_row(worksheet: Worksheet, row: list[CellValue]) -> None:
    worksheet.append(row)
    # Text starting with "=" is text the caller gave, never a formula to run.
    for cell in worksheet[worksheet.max_row]:
        if isinstance(cell.value, str) and cell.value.startswith("="):
            cell.data_type = "s"


def create_excel(content: ExcelContent) -> bytes:
    names = [sheet.name for sheet in content.sheets]
    if len(set(names)) != len(names):
        raise OfficeError("two sheets have the same name")
    workbook = Workbook()
    if workbook.active is not None:
        workbook.remove(workbook.active)
    for sheet in content.sheets:
        _check_rows(sheet)
        worksheet = workbook.create_sheet(sheet.name)
        for row in sheet.rows:
            _append_row(worksheet, row)
    return _save_excel(workbook)


def edit_excel_cells(data: bytes, edits: list[CellEdit]) -> bytes:
    """``data`` with each named cell set; a sheet that is missing is added."""
    if not edits:
        raise OfficeError("give at least one cell to set")
    workbook = _open_excel(data)
    for edit in edits:
        if not _CELL_REF.match(edit.cell):
            raise OfficeError(f"{edit.cell!r} is not a cell reference such as B3")
        worksheet = (
            workbook[edit.sheet]
            if edit.sheet in workbook.sheetnames
            else workbook.create_sheet(edit.sheet)
        )
        _check_cell_text(edit.value)
        cell = worksheet[edit.cell.upper()]
        cell.value = edit.value
        if isinstance(edit.value, str) and edit.value.startswith("="):
            cell.data_type = "s"
    return _save_excel(workbook)


def append_excel_rows(data: bytes, sheet: SheetContent) -> bytes:
    """``data`` with ``sheet``'s rows added under its existing rows."""
    _check_rows(sheet)
    workbook = _open_excel(data)
    worksheet = (
        workbook[sheet.name]
        if sheet.name in workbook.sheetnames
        else workbook.create_sheet(sheet.name)
    )
    for row in sheet.rows:
        _append_row(worksheet, row)
    return _save_excel(workbook)


def _save_powerpoint(deck: PowerPointDeck) -> bytes:
    buffer = BytesIO()
    deck.save(buffer)
    return buffer.getvalue()


def _open_powerpoint(data: bytes) -> PowerPointDeck:
    _check_zip(data, "PowerPoint deck (.pptx)")
    try:
        return Presentation(BytesIO(data))
    except Exception as error:  # python-pptx raises several unrelated types
        raise OfficeError("that file is not a readable PowerPoint deck (.pptx)") from error


def _add_slides(deck: PowerPointDeck, content: PowerPointContent) -> None:
    if content.title:
        slide = deck.slides.add_slide(deck.slide_layouts[0])
        if slide.shapes.title is None:
            raise OfficeError("that deck's title layout has no title")
        slide.shapes.title.text = content.title
    for item in content.slides:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        if slide.shapes.title is None:
            raise OfficeError("that deck's slide layout has no title")
        slide.shapes.title.text = item.title
        body_shape = slide.placeholders[1]
        if not isinstance(body_shape, Shape):
            raise OfficeError("that deck's slide layout has no body")
        body = body_shape.text_frame
        for index, bullet in enumerate(item.bullets):
            paragraph = body.paragraphs[0] if index == 0 else body.add_paragraph()
            paragraph.text = bullet


def create_powerpoint(content: PowerPointContent) -> bytes:
    deck = Presentation()
    _add_slides(deck, content)
    return _save_powerpoint(deck)


def append_powerpoint(data: bytes, content: PowerPointContent) -> bytes:
    """``data`` with ``content``'s slides added at the end."""
    deck = _open_powerpoint(data)
    _add_slides(deck, content)
    return _save_powerpoint(deck)


def replace_powerpoint_text(
    data: bytes, old: str, new: str, replace_all: bool
) -> tuple[bytes, int]:
    """Replace ``old`` in slide text; the count of paragraphs changed."""
    if not old:
        raise OfficeError("the text to replace must not be empty")
    deck = _open_powerpoint(data)
    matching = [
        paragraph
        for slide in deck.slides
        for shape in slide.shapes
        if isinstance(shape, Shape) and shape.has_text_frame
        for paragraph in shape.text_frame.paragraphs
        if old in paragraph.text
    ]
    if not matching:
        raise OfficeError("that text is not in the deck's slides")
    if not replace_all and len(matching) > 1:
        raise OfficeError(
            f"the text occurs in {len(matching)} paragraphs; add surrounding text to "
            "make it unique, or set replace_all"
        )
    for paragraph in matching:
        if not replace_all and paragraph.text.count(old) > 1:
            raise OfficeError(
                "the text occurs more than once in one paragraph; add surrounding "
                "text to make it unique, or set replace_all"
            )
        paragraph.text = (
            paragraph.text.replace(old, new) if replace_all else paragraph.text.replace(old, new, 1)
        )
    return _save_powerpoint(deck), len(matching)


def describe_office(suffix: str, data: bytes) -> str:
    """One line naming what ``data`` holds, for a result or a card."""
    if suffix == ".docx":
        document = _open_word(data)
        words = sum(len(paragraph.text.split()) for paragraph in document.paragraphs)
        return f"Word document, {len(document.paragraphs)} paragraphs, {words} words"
    if suffix == ".xlsx":
        workbook = _open_excel(data)
        sheets = ", ".join(
            f"{name} ({workbook[name].max_row} rows)" for name in workbook.sheetnames
        )
        return f"Excel workbook, sheets: {sheets}"
    if suffix == ".pptx":
        deck = _open_powerpoint(data)
        return f"PowerPoint deck, {len(deck.slides)} slides"
    raise OfficeError(f"{suffix or 'that extension'} is not .docx, .xlsx or .pptx")
