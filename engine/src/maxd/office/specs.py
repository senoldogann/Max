"""What a Word, Excel or PowerPoint file is made from, as the model gives it.

Each spec is small and bounded: the model names the text, the rows or the
slides, and Max makes the file. Nothing here reads or writes a file.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_PARAGRAPHS: int = 500
MAX_TABLES: int = 20
MAX_TABLE_ROWS: int = 100
MAX_TABLE_CELLS: int = 20
MAX_SHEETS: int = 50
MAX_SHEET_ROWS: int = 5_000
MAX_SLIDES: int = 100

type CellValue = str | int | float | None


class _Spec(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ParagraphSpec(_Spec):
    """One paragraph: body text, a heading of level 1 to 6, or a bullet."""

    text: Annotated[str, Field(min_length=1, max_length=4_000)]
    heading: Annotated[int | None, Field(ge=1, le=6)] = None
    bullet: bool = False


class TableSpec(_Spec):
    """A table: rows of cells, the first row a header unless ``header`` is false."""

    rows: Annotated[
        list[
            Annotated[
                list[Annotated[str, Field(max_length=500)]], Field(max_length=MAX_TABLE_CELLS)
            ]
        ],
        Field(min_length=1, max_length=MAX_TABLE_ROWS),
    ]
    header: bool = True


class DocumentSpec(_Spec):
    """A Word document: an optional title, then paragraphs and tables in order."""

    title: Annotated[str | None, Field(max_length=200)] = None
    paragraphs: Annotated[list[ParagraphSpec], Field(max_length=MAX_PARAGRAPHS)] = []
    tables: Annotated[list[TableSpec], Field(max_length=MAX_TABLES)] = []


class SheetSpec(_Spec):
    """One sheet: its title, then rows of values; a text starting with ``=`` is a formula."""

    title: Annotated[str, Field(min_length=1, max_length=31)]
    rows: Annotated[
        list[Annotated[list[CellValue], Field(max_length=100)]],
        Field(max_length=MAX_SHEET_ROWS),
    ] = []


class WorkbookSpec(_Spec):
    """An Excel workbook: one or more sheets."""

    sheets: Annotated[list[SheetSpec], Field(min_length=1, max_length=MAX_SHEETS)]


class SlideSpec(_Spec):
    """One slide: a title, bullets and optional speaker notes."""

    title: Annotated[str, Field(max_length=200)] = ""
    bullets: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=500)]], Field(max_length=20)
    ] = []
    notes: Annotated[str, Field(max_length=2_000)] = ""


class PresentationSpec(_Spec):
    """A PowerPoint presentation: one or more slides."""

    slides: Annotated[list[SlideSpec], Field(min_length=1, max_length=MAX_SLIDES)]


#: The spec each kind of file is made from, by the kind its suffix names.
SPEC_FOR_KIND: dict[str, type[DocumentSpec] | type[WorkbookSpec] | type[PresentationSpec]] = {
    "document": DocumentSpec,
    "workbook": WorkbookSpec,
    "presentation": PresentationSpec,
}

#: The argument each kind of file is given under, by the kind its suffix names.
ARGUMENT_FOR_KIND: dict[str, Literal["document", "workbook", "presentation"]] = {
    "document": "document",
    "workbook": "workbook",
    "presentation": "presentation",
}
