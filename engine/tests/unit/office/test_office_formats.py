"""Making, adding to and reading Word, Excel and PowerPoint files (task 616)."""

import io
import zipfile
from pathlib import Path

import pytest

from maxd.office.package import (
    MAX_PARTS,
    office_kind,
    package_problem,
    unreadable_office_file,
)
from maxd.office.read import OfficeError, office_text, read_office_file
from maxd.office.specs import DocumentSpec, PresentationSpec, WorkbookSpec
from maxd.office.write import (
    append_document,
    append_presentation,
    append_workbook,
    create_document,
    create_presentation,
    create_workbook,
)


def _document() -> DocumentSpec:
    return DocumentSpec.model_validate(
        {
            "title": "Quarterly report",
            "paragraphs": [
                {"text": "Summary", "heading": 1},
                {"text": "Sales grew."},
                {"text": "First point", "bullet": True},
            ],
            "tables": [{"rows": [["Region", "Sales"], ["North", "12"]]}],
        }
    )


def _workbook() -> WorkbookSpec:
    return WorkbookSpec.model_validate(
        {"sheets": [{"title": "Sales", "rows": [["Region", "Total"], ["North", 12]]}]}
    )


def _presentation() -> PresentationSpec:
    return PresentationSpec.model_validate(
        {"slides": [{"title": "Welcome", "bullets": ["One", "Two"], "notes": "Say hello."}]}
    )


def test_a_document_reads_back_as_its_headings_paragraphs_and_table() -> None:
    text = office_text("document", create_document(_document()))
    assert "Quarterly report" in text
    assert "# Summary" in text
    assert "Sales grew." in text
    assert "- First point" in text
    assert "Region | Sales" in text
    assert "North | 12" in text


def test_adding_to_a_document_keeps_what_it_held() -> None:
    first = create_document(_document())
    second = append_document(
        first, DocumentSpec.model_validate({"paragraphs": [{"text": "Added later."}]})
    )
    text = office_text("document", second)
    assert "Sales grew." in text
    assert text.rstrip().endswith("Added later.")


def test_a_workbook_reads_back_its_sheets_and_cells() -> None:
    text = office_text("workbook", create_workbook(_workbook()))
    assert "## Sheet: Sales" in text
    assert "A1: Region | B1: Total" in text
    assert "A2: North | B2: 12" in text


def test_a_formula_reads_back_as_its_text_and_its_worked_out_value() -> None:
    data = create_workbook(
        WorkbookSpec.model_validate({"sheets": [{"title": "S", "rows": [[1, 2, "=SUM(A1:B1)"]]}]})
    )
    text = office_text("workbook", data)
    assert "C1: =SUM(A1:B1) (not worked out yet)" in text


def test_adding_to_a_workbook_writes_below_the_last_row_and_makes_new_sheets() -> None:
    first = create_workbook(_workbook())
    second = append_workbook(
        first,
        WorkbookSpec.model_validate(
            {
                "sheets": [
                    {"title": "Sales", "rows": [["South", 7]]},
                    {"title": "Costs", "rows": [["Rent", 3]]},
                ]
            }
        ),
    )
    text = office_text("workbook", second)
    assert "A3: South | B3: 7" in text
    assert "## Sheet: Costs" in text
    assert "A1: Rent | B1: 3" in text


def test_a_presentation_reads_back_its_slides_bullets_and_notes() -> None:
    text = office_text("presentation", create_presentation(_presentation()))
    assert "## Slide 1: Welcome" in text
    assert "One" in text
    assert "Two" in text
    assert "Notes: Say hello." in text


def test_adding_to_a_presentation_puts_the_new_slides_last() -> None:
    first = create_presentation(_presentation())
    second = append_presentation(
        first, PresentationSpec.model_validate({"slides": [{"title": "Second"}]})
    )
    text = office_text("presentation", second)
    assert "## Slide 2: Second" in text
    assert text.index("## Slide 1") < text.index("## Slide 2")


def test_a_file_with_no_text_says_so() -> None:
    assert office_text("document", create_document(DocumentSpec())) == (
        "The Word document has no text."
    )


def test_a_long_file_is_cut_with_a_marker() -> None:
    spec = DocumentSpec.model_validate(
        {"paragraphs": [{"text": "word " * 100} for _ in range(200)]}
    )
    text = office_text("document", create_document(spec))
    assert len(text) < 41_000
    assert text.endswith("Read it in another program.]")


def test_a_file_of_before_2007_is_named_with_the_format_to_save_it_as() -> None:
    assert unreadable_office_file("old.doc", b"") == (
        "a .doc file is of the format of before 2007; save it as .docx"
    )
    assert unreadable_office_file("old.xls", b"") is not None
    assert unreadable_office_file("old.ppt", b"") is not None


def test_a_locked_office_file_is_named() -> None:
    head = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    assert unreadable_office_file("locked.docx", head) == (
        "the .docx file is locked with a password; save a copy without one"
    )


def test_a_file_is_an_office_file_only_when_its_suffix_and_first_bytes_agree() -> None:
    assert office_kind("a.docx", b"PK\x03\x04") == "document"
    assert office_kind("a.XLSX", b"PK\x03\x04") == "workbook"
    assert office_kind("a.xlsm", b"PK\x03\x04") == "workbook"
    assert office_kind("a.pptx", b"PK\x03\x04") == "presentation"
    assert office_kind("a.docx", b"hello") is None
    assert office_kind("a.txt", b"PK\x03\x04") is None


def _package(parts: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as package:
        for name, data in parts.items():
            package.writestr(name, data)
    return buffer.getvalue()


def test_a_plain_package_is_read() -> None:
    assert package_problem("document", _package({"word/document.xml": b"<x/>"})) is None


def test_a_part_that_unpacks_too_large_is_refused() -> None:
    problem = package_problem(
        "document", _package({"word/document.xml": b"0" * (17 * 1024 * 1024)})
    )
    assert problem is not None
    assert "more than Max reads of one part" in problem


def test_a_part_packed_too_tightly_is_refused() -> None:
    problem = package_problem("document", _package({"word/media/a.bin": b"\0" * (2 * 1024 * 1024)}))
    assert problem is not None
    assert "times smaller" in problem


def test_a_package_with_too_many_parts_is_refused() -> None:
    parts = {f"p/{number}.bin": b"" for number in range(MAX_PARTS + 1)}
    problem = package_problem("document", _package(parts))
    assert problem is not None
    assert "more than Max reads" in problem


def test_a_locked_part_is_refused() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        info = zipfile.ZipInfo("word/document.xml")
        package.writestr(info, b"<x/>")
        # The central directory is written on close, so the bit lands there.
        info.flag_bits |= 0x1
    problem = package_problem("document", buffer.getvalue())
    assert problem is not None
    assert "locked" in problem


def test_reading_a_file_that_is_not_office_names_it(tmp_path: Path) -> None:
    path = tmp_path / "notes.docx"
    path.write_bytes(b"just text")
    with pytest.raises(OfficeError, match="not a Word, Excel or PowerPoint file"):
        read_office_file(path)


def test_reading_a_file_of_before_2007_names_the_format_to_save_it_as(tmp_path: Path) -> None:
    path = tmp_path / "old.docx"
    path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest")
    with pytest.raises(OfficeError, match="save a copy without one"):
        read_office_file(path)


def test_reading_a_file_returns_its_text_and_its_identity(tmp_path: Path) -> None:
    path = tmp_path / "report.docx"
    path.write_bytes(create_document(_document()))
    looked = read_office_file(path)
    assert "Quarterly report" in looked.text
    assert len(looked.files) == 1
