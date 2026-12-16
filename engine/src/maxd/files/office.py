"""Create and edit Word, Excel and PowerPoint files as bytes (task 865).

This slice builds Word documents; Excel and PowerPoint follow in the same
module.

Pure content in, bytes out: the file tools own paths, the gate, the refused
roots and the undo journal, and hand this module only validated content and,
for an edit, the file's current bytes. Nothing here touches the disk, so a
refused or failed call leaves the file as it was. Error texts name the
format and the problem, never the file's own text.
"""

from io import BytesIO
from typing import Literal

from docx import Document
from docx.document import Document as WordDocument
from pydantic import BaseModel, ConfigDict, Field

#: The extensions this module builds, lowercase with the dot.
OFFICE_SUFFIXES = (".docx", ".xlsx", ".pptx")

_MAX_TEXT = 100_000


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


def _save_word(document: WordDocument) -> bytes:
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _open_word(data: bytes) -> WordDocument:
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
    changed = 0
    for paragraph in document.paragraphs:
        if old not in paragraph.text:
            continue
        if not replace_all and old != paragraph.text and paragraph.text.count(old) > 1:
            raise OfficeError(
                "that text appears more than once in one paragraph; "
                "give more of the paragraph or replace every occurrence"
            )
        text = (
            paragraph.text.replace(old, new) if replace_all else paragraph.text.replace(old, new, 1)
        )
        if paragraph.runs:
            paragraph.runs[0].text = text
            for run in paragraph.runs[1:]:
                run.text = ""
        else:
            paragraph.add_run(text)
        changed += 1
        if not replace_all:
            break
    if not changed:
        raise OfficeError("that text is not in the document's paragraphs")
    return _save_word(document), changed


def describe_office(suffix: str, data: bytes) -> str:
    """One line naming what ``data`` holds, for a result or a card."""
    if suffix == ".docx":
        document = _open_word(data)
        words = sum(len(paragraph.text.split()) for paragraph in document.paragraphs)
        return f"Word document, {len(document.paragraphs)} paragraphs, {words} words"
    raise OfficeError(f"{suffix or 'that extension'} is not .docx")
