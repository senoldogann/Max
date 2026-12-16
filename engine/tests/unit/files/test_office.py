"""Office files built and edited as bytes, opened back to check (task 865)."""

from io import BytesIO

import pytest
from docx import Document

from maxd.files.office import (
    OfficeError,
    WordBlock,
    WordContent,
    append_word,
    create_word,
    describe_office,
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


def test_unreadable_existing_file_is_an_office_error() -> None:
    with pytest.raises(OfficeError, match="not a readable Word"):
        append_word(b"not a zip", WordContent(blocks=[WordBlock(text="x")]))
    with pytest.raises(OfficeError, match=r"not \.docx"):
        describe_office(".odt", b"")
