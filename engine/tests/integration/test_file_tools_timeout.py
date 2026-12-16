"""A file call that times out on a privacy prompt changes nothing later (task 322 review, F5).

The worker thread is held by a blocked fake, the call times out, then the
fake is released: the write must not land. A change that had already begun
is reported as possibly still completing.
"""

import threading
from pathlib import Path

import pytest

from maxd.files.access import FileAccess
from maxd.files.journal import JOURNAL_DIR_NAME, UndoJournal
from support.file_tools_fixture import FilePlace, guarded, now

_SHORT = 0.2
_RELEASE_WAIT = 5.0


@pytest.fixture(autouse=True)
def _temp_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HOME", str(tmp_path / "home"))


class _HeldJournal(UndoJournal):
    """A journal whose record waits, as a thread parked on a privacy prompt would."""

    def __init__(self, directory: Path) -> None:
        super().__init__(directory, now)
        self.entered = threading.Event()
        self.release = threading.Event()
        self.left = threading.Event()

    def record(self, path: Path, previous: bytes, after: bytes, before_marked: bool) -> None:
        self.entered.set()
        self.release.wait(_RELEASE_WAIT)
        try:
            super().record(path, previous, after, before_marked)
        finally:
            self.left.set()


class _HeldTrash:
    """A Trash whose move waits after it has begun."""

    def __init__(self) -> None:
        self.release = threading.Event()
        self.moved: list[Path] = []

    def trash(self, path: Path) -> Path:
        self.release.wait(_RELEASE_WAIT)
        self.moved.append(path)
        return path


def test_a_write_that_timed_out_never_lands(tmp_path: Path) -> None:
    home = tmp_path / "home"
    journal = _HeldJournal(home / "Library" / "Application Support" / "Max" / JOURNAL_DIR_NAME)
    place = FilePlace(tmp_path, None, journal)
    place.workspace.mkdir()
    target = place.workspace / "plan.md"
    target.write_text("before")
    tools = place.tools_with(FileAccess(2, _SHORT, place.home))
    run = place.run("full_auto")
    try:
        result = guarded(tools.write(run, {"path": "plan.md", "content": "after"}))
        assert journal.entered.is_set()
        assert result.is_error and "nothing from this call was changed" in result.text
    finally:
        journal.release.set()
    assert journal.left.wait(_RELEASE_WAIT)
    # The worker went on after the release, and its guard stopped the replace.
    assert target.read_text() == "before"
    assert [p.name for p in place.workspace.iterdir()] == ["plan.md"]


def test_a_trash_that_had_begun_says_it_may_still_complete(tmp_path: Path) -> None:
    trasher = _HeldTrash()
    place = FilePlace(tmp_path, trasher, None)
    place.workspace.mkdir()
    (place.workspace / "old.txt").write_text("x")
    tools = place.tools_with(FileAccess(2, _SHORT, place.home))
    run = place.run("full_auto")
    try:
        result = guarded(tools.trash(run, {"path": "old.txt"}))
    finally:
        trasher.release.set()
    assert result.is_error
    assert "had already started and may still complete" in result.text
    assert "file_read" in result.text


def test_the_pool_is_its_own(tmp_path: Path) -> None:
    """Calls parked on prompts fill the file pool only: the loop's default executor stays free."""
    trasher = _HeldTrash()
    place = FilePlace(tmp_path, trasher, None)
    place.workspace.mkdir()
    for name in ("a", "b", "c"):
        (place.workspace / name).write_text(name)
    tools = place.tools_with(FileAccess(2, _SHORT, place.home))
    run = place.run("full_auto")
    try:
        results = [guarded(tools.trash(run, {"path": name})) for name in ("a", "b", "c")]
    finally:
        trasher.release.set()
    # Two workers are parked; the third call waited in the queue, timed out and never ran.
    assert all(result.is_error for result in results)
    assert "nothing from this call was changed" in results[2].text
    assert (place.workspace / "c").exists()
