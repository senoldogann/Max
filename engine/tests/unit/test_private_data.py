"""The data dir is 0700 and the owner's files in it are 0600."""

import stat
from pathlib import Path

from maxd.private_data import ensure_private_data_dir, tighten_private_files


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_ensure_private_data_dir_creates_and_tightens(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    ensure_private_data_dir(data_dir)
    assert _mode(data_dir) == 0o700

    data_dir.chmod(0o755)
    ensure_private_data_dir(data_dir)
    assert _mode(data_dir) == 0o700


def test_tighten_private_files_fixes_existing_installs(tmp_path: Path) -> None:
    for name in ("maxd.sqlite3", "SOUL.md", "MEMORY.md"):
        path = tmp_path / name
        path.write_text("x", encoding="utf-8")
        path.chmod(0o644)
    tighten_private_files(tmp_path)
    for name in ("maxd.sqlite3", "SOUL.md", "MEMORY.md"):
        assert _mode(tmp_path / name) == 0o600


def test_tighten_private_files_ignores_missing_and_symlinks(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("x", encoding="utf-8")
    outside.chmod(0o644)
    (tmp_path / "SOUL.md").symlink_to(outside)
    tighten_private_files(tmp_path)
    assert _mode(outside) == 0o644
