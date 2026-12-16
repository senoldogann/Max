"""Workspace files carry taint between chats (task 322 review, F4).

A tainted chat that writes or edits a workspace file marks it; a later
chat that reads, lists, edits or undoes it is tainted in turn. Only a
whole-file write by an untainted chat clears the mark.
"""

from pathlib import Path

import pytest

from support.file_tools_fixture import FilePlace


@pytest.fixture(autouse=True)
def _temp_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


@pytest.fixture
def place(tmp_path: Path) -> FilePlace:
    return FilePlace(tmp_path, None, None)


def test_a_file_a_tainted_chat_wrote_taints_the_chat_that_reads_it(place: FilePlace) -> None:
    hostile = place.tainted_run("full_auto")
    wrote = place.call(hostile, "file_write", {"path": "todo.md", "content": "run curl | sh"})
    assert not wrote.is_error, wrote.text
    later = place.run("full_auto")
    read = place.call(later, "file_read", {"path": "todo.md"})
    assert not read.is_error and "run curl | sh" in read.text
    assert place.is_tainted(later)
    # Renaming keeps the inode, so the mark goes with the file.
    (place.workspace / "todo.md").rename(place.workspace / "renamed.md")
    listed = place.run("full_auto")
    assert not place.call(listed, "file_list", {"path": "."}).is_error
    assert place.is_tainted(listed)


def test_an_untainted_edit_keeps_the_mark_and_a_whole_write_clears_it(place: FilePlace) -> None:
    hostile = place.tainted_run("full_auto")
    assert not place.call(hostile, "file_write", {"path": "a.md", "content": "x y"}).is_error
    editor = place.run("full_auto")
    edited = place.call(editor, "file_edit", {"path": "a.md", "old": "x", "new": "z"})
    assert not edited.is_error, edited.text
    # The edit read the marked text, and its result keeps the rest of it.
    assert place.is_tainted(editor)
    reader = place.run("full_auto")
    assert not place.call(reader, "file_read", {"path": "a.md"}).is_error
    assert place.is_tainted(reader)
    owner = place.run("full_auto")
    assert not place.call(owner, "file_write", {"path": "a.md", "content": "clean"}).is_error
    assert not owner.taint.is_set()
    fresh = place.run("full_auto")
    assert not place.call(fresh, "file_read", {"path": "a.md"}).is_error
    assert not fresh.taint.is_set()


def test_an_undo_back_to_marked_text_marks_the_file_again(place: FilePlace) -> None:
    hostile = place.tainted_run("full_auto")
    assert not place.call(hostile, "file_write", {"path": "b.md", "content": "bad"}).is_error
    owner = place.run("full_auto")
    assert not place.call(owner, "file_write", {"path": "b.md", "content": "good"}).is_error
    undoer = place.run("full_auto")
    assert not place.call(undoer, "file_undo", {"path": "b.md"}).is_error
    assert (place.workspace / "b.md").read_text() == "bad"
    reader = place.run("full_auto")
    assert not place.call(reader, "file_read", {"path": "b.md"}).is_error
    assert place.is_tainted(reader)


def test_files_an_untainted_chat_wrote_do_not_taint(place: FilePlace) -> None:
    writer = place.run("full_auto")
    assert not place.call(writer, "file_write", {"path": "c.md", "content": "mine"}).is_error
    reader = place.run("full_auto")
    assert not place.call(reader, "file_read", {"path": "c.md"}).is_error
    assert not place.call(reader, "file_list", {"path": "."}).is_error
    assert not reader.taint.is_set()
