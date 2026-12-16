"""Private, bounded memory backups."""

import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

from maxd.memory.backups import BACKUP_LIMIT, back_up


def test_private_backups_keep_only_the_latest_ten(tmp_path: Path) -> None:
    directory = tmp_path / "memory-backups"
    start = datetime(2026, 12, 10, tzinfo=UTC)
    for i in range(BACKUP_LIMIT + 2):
        back_up(directory, "memory", f"revision {i}".encode(), start + timedelta(seconds=i))
    (directory / "owner.md").write_text("leave this alone", encoding="utf-8")
    back_up(directory, "memory", b"revision 12", start + timedelta(seconds=12))
    files = sorted(directory.glob("MEMORY-*.md"))
    assert [file.read_bytes() for file in files] == [f"revision {i}".encode() for i in range(3, 13)]
    assert all(stat.S_IMODE(file.stat().st_mode) == 0o600 for file in files)
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert (directory / "owner.md").read_text(encoding="utf-8") == "leave this alone"


def test_each_file_rotates_its_own_backups(tmp_path: Path) -> None:
    directory = tmp_path / "memory-backups"
    start = datetime(2026, 12, 10, tzinfo=UTC)
    # Two copies in the same instant still get a name each.
    back_up(directory, "soul", b"soul 0", start)
    back_up(directory, "soul", b"soul 1", start)
    for i in range(BACKUP_LIMIT + 2):
        back_up(directory, "memory", f"memory {i}".encode(), start + timedelta(seconds=i))
    souls = sorted(directory.glob("SOUL-*.md"))
    memories = sorted(directory.glob("MEMORY-*.md"))
    assert [file.read_bytes() for file in souls] == [b"soul 0", b"soul 1"]
    assert [file.read_bytes() for file in memories] == [
        f"memory {i}".encode() for i in range(2, BACKUP_LIMIT + 2)
    ]
