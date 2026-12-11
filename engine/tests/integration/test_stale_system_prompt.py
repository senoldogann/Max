"""Integration test: maxd start sweeps a stale system-prompt file.

A crash or kill -9 leaves the run's 0600 ``.system-prompt-*.txt`` in the
data dir holding SOUL.md and MEMORY.md. Building the app on that data dir
(the start path) must delete the planted file while leaving a symlink of
the same shape and its target alone.
"""

from pathlib import Path

from maxd.api import create_app
from maxd.settings import Settings


def test_start_removes_a_planted_system_prompt_file(tmp_path: Path) -> None:
    stale = tmp_path / ".system-prompt-planted.txt"
    stale.write_text("SOUL\nMEMORY\n", encoding="utf-8")
    outside = tmp_path / "outside.txt"
    outside.write_text("keep me", encoding="utf-8")
    link = tmp_path / ".system-prompt-link.txt"
    link.symlink_to(outside)
    keeper = tmp_path / "keep.txt"
    keeper.write_text("keep me too", encoding="utf-8")

    create_app(Settings(data_dir=tmp_path), None)

    assert not stale.exists()
    assert link.is_symlink()
    assert outside.read_text(encoding="utf-8") == "keep me"
    assert keeper.exists()
