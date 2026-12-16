"""Office files built and edited as bytes, opened back to check (task 865)."""

from io import BytesIO

import pytest
from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from openpyxl import load_workbook
from pptx import Presentation
from pptx.shapes.autoshape import Shape

from maxd.files import office
from maxd.files.office import (
    CellEdit,
    ExcelContent,
    OfficeError,
    PowerPointContent,
    SheetContent,
    SlideContent,
    WordBlock,
    WordContent,
    append_excel_rows,
    append_powerpoint,
    append_word,
    create_excel,
    create_powerpoint,
    create_word,
    describe_office,
    edit_excel_cells,
    replace_powerpoint_text,
    replace_word_text,
)


def _word_texts(data: bytes) -> list[str]:
    return [paragraph.text for paragraph in Document(BytesIO(data)).paragraphs]


def test_create_word_opens_back_with_title_headings_and_bullets() -> None:
    data = create_word(
        WordContent(
            title="Report",
            blocks=[
                WordBlock(kind="heading", text="Findings", level=1),
                WordBlock(text="All clear."),
                WordBlock(kind="bullet", text="First point"),
            ],
        )
    )
    assert _word_texts(data) == ["Report", "Findings", "All clear.", "First point"]
    assert describe_office(".docx", data).startswith("Word document, 4 paragraphs")


def test_append_and_replace_word_text() -> None:
    data = create_word(WordContent(blocks=[WordBlock(text="Hello world")]))
    data = append_word(data, WordContent(blocks=[WordBlock(text="Second line")]))
    data, changed = replace_word_text(data, "world", "there", replace_all=False)
    assert changed == 1
    assert _word_texts(data) == ["Hello there", "Second line"]
    with pytest.raises(OfficeError, match="not in the document"):
        replace_word_text(data, "missing", "x", replace_all=True)


def test_replace_word_text_in_two_paragraphs_is_refused_without_replace_all() -> None:
    """t3, task 865 slice 3: refuse like the text edit tool, never replace the first only."""
    data = create_word(
        WordContent(blocks=[WordBlock(text="Draft one"), WordBlock(text="Draft two")])
    )
    with pytest.raises(OfficeError, match="occurs in 2 paragraphs"):
        replace_word_text(data, "Draft", "Final", replace_all=False)
    data, changed = replace_word_text(data, "Draft", "Final", replace_all=True)
    assert changed == 2
    assert _word_texts(data) == ["Final one", "Final two"]


def test_create_excel_opens_back_with_typed_cells() -> None:
    data = create_excel(
        ExcelContent(
            sheets=[
                SheetContent(name="Budget", rows=[["Item", "Cost"], ["Rent", 900], ["Paid", True]]),
                SheetContent(name="Notes", rows=[["hello"]]),
            ]
        )
    )
    workbook = load_workbook(BytesIO(data))
    assert workbook.sheetnames == ["Budget", "Notes"]
    assert workbook["Budget"]["B2"].value == 900
    assert workbook["Budget"]["B3"].value is True
    assert "Budget (3 rows)" in describe_office(".xlsx", data)


def test_edit_excel_cells_and_append_rows() -> None:
    data = create_excel(ExcelContent(sheets=[SheetContent(name="Budget", rows=[["Rent", 900]])]))
    data = edit_excel_cells(
        data,
        [
            CellEdit(sheet="Budget", cell="b1", value=950),
            CellEdit(sheet="New", cell="A1", value="x"),
        ],
    )
    data = append_excel_rows(data, SheetContent(name="Budget", rows=[["Food", 200]]))
    workbook = load_workbook(BytesIO(data))
    assert workbook["Budget"]["B1"].value == 950
    assert workbook["Budget"]["A2"].value == "Food"
    assert workbook["New"]["A1"].value == "x"
    with pytest.raises(OfficeError, match="not a cell reference"):
        edit_excel_cells(data, [CellEdit(sheet="Budget", cell="1B", value=1)])


def test_duplicate_sheet_names_are_refused() -> None:
    with pytest.raises(OfficeError, match="same name"):
        create_excel(ExcelContent(sheets=[SheetContent(name="A"), SheetContent(name="A")]))


def _slide_texts(data: bytes) -> list[str]:
    texts: list[str] = []
    for slide in Presentation(BytesIO(data)).slides:
        for shape in slide.shapes:
            if isinstance(shape, Shape) and shape.has_text_frame and shape.text_frame.text:
                texts.append(shape.text_frame.text)
    return texts


def test_create_powerpoint_opens_back_with_title_and_bullets() -> None:
    data = create_powerpoint(
        PowerPointContent(
            title="Launch",
            slides=[SlideContent(title="Plan", bullets=["One", "Two"])],
        )
    )
    assert _slide_texts(data) == ["Launch", "Plan", "One\nTwo"]
    assert describe_office(".pptx", data) == "PowerPoint deck, 2 slides"


def test_append_and_replace_powerpoint_text() -> None:
    data = create_powerpoint(
        PowerPointContent(slides=[SlideContent(title="Draft plan", bullets=["Ship it"])])
    )
    data = append_powerpoint(
        data, PowerPointContent(slides=[SlideContent(title="Next", bullets=[])])
    )
    data, changed = replace_powerpoint_text(data, "Draft", "Final", replace_all=False)
    assert changed == 1
    assert _slide_texts(data) == ["Final plan", "Ship it", "Next"]
    with pytest.raises(OfficeError, match="not in the deck"):
        replace_powerpoint_text(data, "missing", "x", replace_all=True)


def test_replace_powerpoint_text_in_two_paragraphs_is_refused_without_replace_all() -> None:
    """t3, task 865 slice 3: the Word rule holds for slides too."""
    data = create_powerpoint(
        PowerPointContent(
            slides=[
                SlideContent(title="Draft", bullets=["Draft again"]),
                SlideContent(title="Other", bullets=[]),
            ]
        )
    )
    with pytest.raises(OfficeError, match="occurs in 2 paragraphs"):
        replace_powerpoint_text(data, "Draft", "Final", replace_all=False)
    data, changed = replace_powerpoint_text(data, "Draft", "Final", replace_all=True)
    assert changed == 2
    assert _slide_texts(data) == ["Final", "Final again", "Other"]


def test_unreadable_existing_file_is_an_office_error() -> None:
    with pytest.raises(OfficeError, match="not a readable Word"):
        append_word(b"not a zip", WordContent(blocks=[WordBlock(text="x")]))
    with pytest.raises(OfficeError, match="not a readable Excel"):
        edit_excel_cells(b"not a zip", [CellEdit(sheet="A", cell="A1", value=1)])
    with pytest.raises(OfficeError, match="not a readable PowerPoint"):
        append_powerpoint(b"not a zip", PowerPointContent())
    with pytest.raises(OfficeError, match=r"not \.docx"):
        describe_office(".odt", b"")


def test_an_office_file_over_the_zip_budget_is_refused_before_parsing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """dot's audit of PR #981: a zip bomb must not reach the parser or the gate."""
    data = create_word(WordContent(blocks=[WordBlock(text="Hello")]))
    monkeypatch.setattr(office, "_MAX_ZIP_EXPANDED", 10)
    with pytest.raises(OfficeError, match="expands past"):
        append_word(data, WordContent(blocks=[WordBlock(text="x")]))
    monkeypatch.setattr(office, "_MAX_ZIP_EXPANDED", 64 * 1024 * 1024)
    monkeypatch.setattr(office, "_MAX_ZIP_MEMBERS", 1)
    with pytest.raises(OfficeError, match="too many parts"):
        describe_office(".docx", data)


def test_excel_text_starting_with_equals_stays_literal() -> None:
    """dot's audit of PR #981: '=1+1' as text must not become a formula."""
    data = create_excel(ExcelContent(sheets=[SheetContent(name="A", rows=[["=1+1"]])]))
    data = append_excel_rows(data, SheetContent(name="A", rows=[["=SUM(A1:A1)"]]))
    data = edit_excel_cells(data, [CellEdit(sheet="A", cell="B1", value="=2+2")])
    workbook = load_workbook(BytesIO(data))
    for ref in ("A1", "A2", "B1"):
        cell = workbook["A"][ref]
        assert cell.data_type == "s", ref
    assert workbook["A"]["A1"].value == "=1+1"


def test_excel_cell_text_over_the_excel_limit_is_refused_not_truncated() -> None:
    """dot's audit of PR #981: openpyxl silently cuts a cell at 32767 chars."""
    with pytest.raises(OfficeError, match="32767"):
        create_excel(ExcelContent(sheets=[SheetContent(name="A", rows=[["x" * 32_768]])]))
    data = create_excel(ExcelContent(sheets=[SheetContent(name="A", rows=[["ok"]])]))
    with pytest.raises(OfficeError, match="32767"):
        append_excel_rows(data, SheetContent(name="A", rows=[["x" * 32_768]]))
    with pytest.raises(OfficeError, match="32767"):
        edit_excel_cells(data, [CellEdit(sheet="A", cell="A1", value="x" * 32_768)])


def _word_with_hyperlink() -> bytes:
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("before ")
    rel_id = document.part.relate_to(
        "https://example.com", RELATIONSHIP_TYPE.HYPERLINK, is_external=True
    )
    link = parse_xml(
        f'<w:hyperlink {nsdecls("w", "r")} r:id="{rel_id}">'
        "<w:r><w:t>link text</w:t></w:r></w:hyperlink>"
    )
    paragraph._p.append(link)  # pyright: ignore[reportPrivateUsage, reportUnknownMemberType]
    paragraph.add_run(" after")
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_word_replace_across_a_hyperlink_is_refused_and_run_local_works() -> None:
    """dot's audit of PR #981: runs exclude link text, so a spanning replace duplicated it."""
    data = _word_with_hyperlink()
    with pytest.raises(OfficeError, match="hyperlink"):
        replace_word_text(data, "before link", "x", replace_all=True)
    with pytest.raises(OfficeError, match="hyperlink"):
        replace_word_text(data, "link text", "x", replace_all=True)
    data, changed = replace_word_text(data, "before", "ahead of", replace_all=False)
    assert changed == 1
    assert _word_texts(data) == ["ahead of link text after"]
