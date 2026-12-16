"""A move to the Trash never follows a link swapped onto the path (task 322 review, F6).

Nothing here reaches the owner's Trash: every move tried is one the kernel
refuses under ``/.nofollow``, so the file stays where it was.
"""

import sys
from pathlib import Path

import pytest

from maxd.files.guard import CallGuard
from maxd.files.operations import trash_item
from maxd.files.trash import MacTrash, TrashFailed

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="the Trash is macOS's")


class _SwapThenTrash:
    """Swaps a folder on the path for a link, after the held-folder check, then trashes."""

    def __init__(self, folder: Path, target: Path) -> None:
        self._folder = folder
        self._target = target

    def trash(self, path: Path) -> Path:
        self._folder.rename(self._folder.with_name("moved-away"))
        self._folder.symlink_to(self._target)
        return MacTrash().trash(path)


def test_a_link_swapped_in_at_the_last_step_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "a.txt").write_text("decoy")
    protected = tmp_path / "LaunchAgents"
    protected.mkdir()
    (protected / "a.txt").write_text("a login item")
    with pytest.raises(TrashFailed):
        trash_item(folder / "a.txt", _SwapThenTrash(folder, protected), CallGuard())
    assert (protected / "a.txt").read_text() == "a login item"
    assert (tmp_path / "moved-away" / "a.txt").read_text() == "decoy"


def test_a_link_anywhere_on_the_path_is_refused(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    (real / "b.txt").write_text("stay")
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(TrashFailed):
        MacTrash().trash(tmp_path / "link" / "b.txt")
    assert (real / "b.txt").read_text() == "stay"
