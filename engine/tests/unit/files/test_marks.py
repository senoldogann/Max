"""A clean write must not inherit a freed inode's taint mark (task 948).

Found by the landq GitHub gate (CI-CD thread, 2026-12-17):
``test_an_untainted_edit_keeps_the_mark_and_a_whole_write_clears_it``
flaked with the fresh reader tainted after a clean whole-file write.
The edit freed the marked file's inode, the clean write's temp file
reused that number, and the never-deleted mark row matched the clean
file. These tests force that reuse directly instead of waiting for
the filesystem to hand the number back.
"""

import os
from pathlib import Path

from maxd.files.marks import CallMarks
from maxd.store.file_taint import FileIdentity, FileTaintStore


def _status(device: int, inode: int) -> os.stat_result:
    return os.stat_result((0o100644, inode, device, 1, 0, 0, 0, 0, 0, 0))


def test_a_clean_write_clears_a_stale_mark_on_a_reused_inode(tmp_path: Path) -> None:
    store = FileTaintStore(tmp_path / "max.db")
    reused = FileIdentity(device=7, inode=4242)
    store.mark(reused, tmp_path / "a.md")
    clean = CallMarks(store, tmp_path / "a.md", workspace=True, tainted=False)
    clean.stamp(_status(reused.device, reused.inode), carried=False)
    assert not store.any_marked((reused,))


def test_a_clean_write_keeps_a_mark_on_another_device(tmp_path: Path) -> None:
    # Lookups go by inode alone, so a same-numbered file on another
    # volume may still be live and marked; clearing it would untaint
    # marked text, the unsafe direction. It stays, and only taints more.
    store = FileTaintStore(tmp_path / "max.db")
    marked = FileIdentity(device=7, inode=4242)
    store.mark(marked, tmp_path / "a.md")
    clean = CallMarks(store, tmp_path / "b.md", workspace=True, tainted=False)
    clean.stamp(_status(device=8, inode=4242), carried=False)
    assert store.any_marked((marked,))


def test_a_carried_mark_still_stamps_the_new_inode(tmp_path: Path) -> None:
    store = FileTaintStore(tmp_path / "max.db")
    editor = CallMarks(store, tmp_path / "a.md", workspace=True, tainted=False)
    editor.stamp(_status(device=7, inode=99), carried=True)
    assert store.any_marked((FileIdentity(device=7, inode=99),))
