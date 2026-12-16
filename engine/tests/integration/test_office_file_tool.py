"""The ``office_file`` tool in a temp home (task 865 slice 3).

Create, append, replace and cell edits in the workspace through the real
gate; the refused roots, the outside-workspace category and taint, and undo
are the file tools' own, reused.
"""

from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pptx.shapes.autoshape import Shape

from maxd.json_types import JsonValue
from maxd.rich_office import OfficeFileItem
from support.file_tools_fixture import FilePlace


@pytest.fixture(autouse=True)
def _temp_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def place(tmp_path: Path) -> FilePlace:
    return FilePlace(tmp_path, None, None)


def test_create_append_and_replace_a_word_file(place: FilePlace) -> None:
    run = place.run("ask_risky")
    made = place.call(
        run,
        "office_file",
        {
            "path": "plan.docx",
            "action": "create",
            "word": {"title": "Plan", "blocks": [{"kind": "paragraph", "text": "one draft"}]},
        },
    )
    assert not made.is_error and "Word document" in made.text, made.text
    again = place.call(
        run, "office_file", {"path": "plan.docx", "action": "create", "word": {"blocks": []}}
    )
    assert again.is_error and "already exists" in again.text
    added = place.call(
        run,
        "office_file",
        {"path": "plan.docx", "action": "append", "word": {"blocks": [{"text": "two"}]}},
    )
    assert not added.is_error, added.text
    edited = place.call(
        run,
        "office_file",
        {"path": "plan.docx", "action": "replace_text", "old": "draft", "new": "final"},
    )
    assert not edited.is_error and "replaced 1" in edited.text, edited.text
    texts = [p.text for p in Document(str(place.workspace / "plan.docx")).paragraphs]
    assert texts == ["Plan", "one final", "two"]
    assert not place.call(run, "file_undo", {"path": "plan.docx"}).is_error
    texts = [p.text for p in Document(str(place.workspace / "plan.docx")).paragraphs]
    assert texts == ["Plan", "one draft", "two"]
    assert place.policy.store.list(("pending",), 10) == []
    assert not run.taint.is_set()


def test_excel_create_set_cells_and_append_rows(place: FilePlace) -> None:
    run = place.run("ask_risky")
    made = place.call(
        run,
        "office_file",
        {
            "path": "budget.xlsx",
            "action": "create",
            "excel": {"sheets": [{"name": "Costs", "rows": [["item", "eur"], ["rent", 900]]}]},
        },
    )
    assert not made.is_error and "Excel workbook" in made.text, made.text
    edited = place.call(
        run,
        "office_file",
        {
            "path": "budget.xlsx",
            "action": "set_cells",
            "cells": [{"sheet": "Costs", "cell": "B2", "value": 950}],
        },
    )
    assert not edited.is_error, edited.text
    added = place.call(
        run,
        "office_file",
        {
            "path": "budget.xlsx",
            "action": "append_rows",
            "sheet": {"name": "Costs", "rows": [["food", 300]]},
        },
    )
    assert not added.is_error, added.text
    sheet = load_workbook(place.workspace / "budget.xlsx")["Costs"]
    assert [row for row in sheet.iter_rows(values_only=True)] == [
        ("item", "eur"),
        ("rent", 950),
        ("food", 300),
    ]


def test_powerpoint_create_and_replace(place: FilePlace) -> None:
    run = place.run("ask_risky")
    made = place.call(
        run,
        "office_file",
        {
            "path": "talk.pptx",
            "action": "create",
            "powerpoint": {"slides": [{"title": "Hello", "bullets": ["draft point"]}]},
        },
    )
    assert not made.is_error and "PowerPoint deck" in made.text, made.text
    edited = place.call(
        run,
        "office_file",
        {"path": "talk.pptx", "action": "replace_text", "old": "draft", "new": "final"},
    )
    assert not edited.is_error, edited.text
    deck = Presentation(str(place.workspace / "talk.pptx"))
    texts = [
        shape.text_frame.text
        for slide in deck.slides
        for shape in slide.shapes
        if isinstance(shape, Shape) and shape.has_text_frame
    ]
    assert any("final point" in text for text in texts)


def test_an_action_that_does_not_fit_is_refused(place: FilePlace) -> None:
    run = place.run("full_auto")
    wrong = place.call(
        run, "office_file", {"path": "a.xlsx", "action": "replace_text", "old": "x", "new": "y"}
    )
    assert wrong.is_error and "set_cells" in wrong.text
    extra = place.call(
        run,
        "office_file",
        {"path": "a.docx", "action": "create", "word": {}, "cells": []},
    )
    assert extra.is_error and "does not take cells" in extra.text
    suffix = place.call(run, "office_file", {"path": "a.txt", "action": "create", "word": {}})
    assert suffix.is_error and ".docx" in suffix.text
    assert not (place.workspace / "a.docx").exists()


def test_an_office_edit_outside_the_workspace_taints(place: FilePlace) -> None:
    run = place.run("full_auto")
    made = place.call(
        run,
        "office_file",
        {
            "path": str(place.notes / "outside.docx"),
            "action": "create",
            "word": {"blocks": [{"text": "secret draft"}]},
        },
    )
    assert not made.is_error, made.text
    probe = place.run("full_auto")
    result = place.call(
        probe,
        "office_file",
        {
            "path": str(place.notes / "outside.docx"),
            "action": "replace_text",
            "old": "absent",
            "new": "absent",
        },
    )
    assert result.is_error and place.is_tainted(probe)


def test_a_refused_root_and_the_outside_category(place: FilePlace) -> None:
    run = place.run("full_auto")
    refused = place.call(
        run,
        "office_file",
        {"path": "~/.ssh/key.docx", "action": "create", "word": {"blocks": []}},
    )
    assert refused.is_error and "never" in refused.text
    place.policy.set_policy("run_commands", "block")
    blocked = place.call(
        run,
        "office_file",
        {
            "path": str(place.notes / "nope.docx"),
            "action": "create",
            "word": {"blocks": []},
        },
    )
    assert blocked.is_error and "run_commands" in blocked.text
    assert not (place.notes / "nope.docx").exists()


def test_a_link_to_a_non_office_file_is_refused_before_any_write(place: FilePlace) -> None:
    """Task 887 (dot's audit of #1027): a resolved path whose suffix is not
    docx/xlsx/pptx must be refused before writing, never after."""
    run = place.run("full_auto")
    made = place.call(
        run, "office_file", {"path": "seed.docx", "action": "create", "word": {"blocks": []}}
    )
    assert not made.is_error, made.text
    target = place.workspace / "target.txt"
    target.write_bytes((place.workspace / "seed.docx").read_bytes())
    before = target.read_bytes()
    (place.workspace / "plan.docx").symlink_to(target)
    result = place.call(
        run,
        "office_file",
        {"path": "plan.docx", "action": "append", "word": {"blocks": [{"text": "two"}]}},
    )
    assert result.is_error and ".docx" in result.text, result.text
    assert target.read_bytes() == before


def test_a_link_to_another_office_suffix_is_refused_before_any_write(place: FilePlace) -> None:
    """Task 913 (dot's static review of #1052): the writer is picked from the
    planned suffix, so a link resolving to another office suffix must be
    refused, never write docx bytes into an .xlsx path labelled a workbook."""
    run = place.run("full_auto")
    made = place.call(
        run, "office_file", {"path": "seed.docx", "action": "create", "word": {"blocks": []}}
    )
    assert not made.is_error, made.text
    target = place.workspace / "sheet.xlsx"
    target.write_bytes((place.workspace / "seed.docx").read_bytes())
    before = target.read_bytes()
    (place.workspace / "report.docx").symlink_to(target)
    result = place.call(
        run,
        "office_file",
        {"path": "report.docx", "action": "append", "word": {"blocks": [{"text": "two"}]}},
    )
    assert result.is_error and ".docx" in result.text, result.text
    assert target.read_bytes() == before
    assert [item.type for item in run.activity.items()] == ["office_file"]


def test_the_result_item_carries_the_exact_path_and_a_short_fallback(place: FilePlace) -> None:
    """Task 887: display text is not an identifier; the fallback keeps the
    home-relative path out and workbook summaries short there."""
    run = place.run("full_auto")
    sheets: list[JsonValue] = [
        {"name": f"Sheet number {index} with a long name", "rows": []} for index in range(6)
    ]
    made = place.call(
        run, "office_file", {"path": "budget.xlsx", "action": "create", "excel": {"sheets": sheets}}
    )
    assert not made.is_error, made.text
    [item] = run.activity.items()
    assert isinstance(item, OfficeFileItem)
    assert item.open_path == str((place.workspace / "budget.xlsx").resolve())
    assert item.size_bytes == len((place.workspace / "budget.xlsx").read_bytes())
    assert "~/" not in item.fallback and str(place.home) not in item.fallback
    assert len(item.fallback) <= len("Created budget.xlsx — ") + 80
    assert len(item.summary) > 80
