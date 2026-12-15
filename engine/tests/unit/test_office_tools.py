"""The office tools: their paths, gate, taint, undo and stored arguments (task 616)."""

import json
from pathlib import Path
from typing import cast

from maxd.activity.actions import action_kind
from maxd.agent.taint import CONDITIONAL_TAINT, TOOL_TRUST, taints_conversation
from maxd.agent.tools.office import OfficeTools
from maxd.files.arguments import stored_arguments
from maxd.files.categories import is_file_tool
from maxd.json_types import JsonObject
from maxd.office.read import office_text
from maxd.office.specs import DocumentSpec
from maxd.office.write import create_document
from support.file_tools_fixture import FilePlace, guarded

_DOCUMENT = {"title": "Report", "paragraphs": [{"text": "Hello."}]}
_WORKBOOK = {"sheets": [{"title": "Sales", "rows": [["North", 12]]}]}


def _office(place: FilePlace) -> OfficeTools:
    return OfficeTools(place.tools)


def _args(**values: object) -> JsonObject:
    return cast(JsonObject, values)


def _call(place: FilePlace, tool: str, arguments: JsonObject):
    office = _office(place)
    handler = {
        "office_read": office.read,
        "office_create": office.create,
        "office_edit": office.edit,
    }[tool]
    return guarded(handler(place.run("ask_risky"), arguments))


def test_office_create_writes_a_document_in_the_workspace(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    result = _call(place, "office_create", _args(path="report.docx", document=_DOCUMENT))
    assert not result.is_error, result.text
    assert "Created" in result.text
    path = place.workspace / "report.docx"
    assert path.exists()
    assert "Hello." in office_text("document", path.read_bytes())


def test_office_create_replaces_and_file_undo_puts_the_old_bytes_back(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    run = place.run("ask_risky")
    office = _office(place)
    guarded(office.create(run, _args(path="report.docx", document=_DOCUMENT)))
    first = (place.workspace / "report.docx").read_bytes()
    guarded(
        office.create(run, _args(path="report.docx", document={"paragraphs": [{"text": "New."}]}))
    )
    assert (place.workspace / "report.docx").read_bytes() != first
    undone = place.call(run, "file_undo", _args(path="report.docx"))
    assert not undone.is_error, undone.text
    assert (place.workspace / "report.docx").read_bytes() == first


def test_office_edit_adds_rows_below_a_sheet(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    run = place.run("ask_risky")
    office = _office(place)
    guarded(office.create(run, _args(path="sales.xlsx", workbook=_WORKBOOK)))
    edited = guarded(
        office.edit(
            run,
            _args(
                path="sales.xlsx", workbook={"sheets": [{"title": "Sales", "rows": [["South", 7]]}]}
            ),
        )
    )
    assert not edited.is_error, edited.text
    text = office_text("workbook", (place.workspace / "sales.xlsx").read_bytes())
    assert "A2: South | B2: 7" in text


def test_office_edit_without_a_file_says_to_create_it(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    result = _call(place, "office_edit", _args(path="report.docx", document=_DOCUMENT))
    assert result.is_error
    assert "office_create" in result.text


def test_a_path_that_is_not_an_office_file_is_refused(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    result = _call(place, "office_create", _args(path="report.txt", document=_DOCUMENT))
    assert result.is_error
    assert "must end in" in result.text


def test_a_spec_of_another_kind_is_refused(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    result = _call(place, "office_create", _args(path="report.docx", workbook=_WORKBOOK))
    assert result.is_error
    assert "document only" in result.text


def test_office_create_outside_the_workspace_is_blocked_by_run_commands(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    place.policy.set_policy("run_commands", "block")
    result = _call(
        place, "office_create", _args(path=str(place.notes / "report.docx"), document=_DOCUMENT)
    )
    assert result.is_error
    assert "Blocked by permissions: run_commands" in result.text
    assert not (place.notes / "report.docx").exists()


def test_an_office_read_outside_the_workspace_taints(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    run = place.run("ask_risky")
    office = _office(place)
    (place.notes / "report.docx").write_bytes(
        create_document(DocumentSpec.model_validate(_DOCUMENT))
    )
    assert not place.is_tainted(run)
    read = guarded(office.read(run, _args(path=str(place.notes / "report.docx"))))
    assert not read.is_error, read.text
    assert place.is_tainted(run)


def test_an_office_read_in_the_workspace_does_not_taint(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    run = place.run("ask_risky")
    office = _office(place)
    guarded(office.create(run, _args(path="report.docx", document=_DOCUMENT)))
    read = guarded(office.read(run, _args(path="report.docx")))
    assert not read.is_error, read.text
    assert not place.is_tainted(run)


def test_office_read_fences_the_text_as_data(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    run = place.run("ask_risky")
    guarded(_office(place).create(run, _args(path="report.docx", document=_DOCUMENT)))
    read = _call(place, "office_read", _args(path="report.docx"))
    assert not read.is_error, read.text
    assert read.text.startswith(str(place.workspace / "report.docx"))
    assert "<file_content nonce=" in read.text


def test_a_refused_path_is_refused_for_an_office_read(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    result = _call(place, "office_read", _args(path=str(place.home / ".ssh" / "key.docx")))
    assert result.is_error
    assert "never reads or changes" in result.text


def test_office_read_of_a_text_file_names_it(tmp_path: Path) -> None:
    place = FilePlace(tmp_path, None, None)
    place.workspace.mkdir(parents=True, exist_ok=True)
    (place.workspace / "notes.docx").write_text("plain text")
    result = _call(place, "office_read", _args(path="notes.docx"))
    assert result.is_error
    assert "not a Word, Excel or PowerPoint file" in result.text


def test_stored_arguments_keep_the_path_and_a_length_not_the_spec() -> None:
    arguments = json.dumps(_args(path="report.docx", document=_DOCUMENT))
    stored = stored_arguments("office_create", arguments)
    assert stored is not None
    parsed = json.loads(stored)
    assert parsed["path"] == "report.docx"
    assert "document" not in parsed
    assert parsed["document_length"] > 0


def test_the_office_tools_are_file_tools_with_an_action_and_a_trust() -> None:
    for tool in ("office_read", "office_create", "office_edit"):
        assert is_file_tool(tool)
        assert action_kind(tool) == "used_mac"
    assert TOOL_TRUST["office_read"] == "conditional"
    assert not taints_conversation("office_read")
    assert "office_read" in CONDITIONAL_TAINT
    assert TOOL_TRUST["office_create"] == "trusted"
    assert TOOL_TRUST["office_edit"] == "trusted"
