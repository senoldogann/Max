"""Task 658: bounded support archives are private and removed on every exit."""

import stat
from io import FileIO
from pathlib import Path

import pytest

from maxd.diagnostics.download_files import (
    BUNDLE_DIRECTORY,
    remove_abandoned_bundles,
    stage_download,
)


def test_published_archive_is_private_and_unlinked_after_use(tmp_path: Path) -> None:
    data = b"synthetic diagnostic archive" * 10_000
    directory = tmp_path / BUNDLE_DIRECTORY
    with stage_download(tmp_path, data) as file:
        entries = list(directory.iterdir())
        assert len(entries) == 1 and entries[0].suffix == ".zip"
        assert stat.S_IMODE(directory.stat().st_mode) == 0o700
        assert stat.S_IMODE(entries[0].stat().st_mode) == 0o600
        assert file.read() == data
    assert list(directory.iterdir()) == []


def test_download_failure_cleans_the_archive(tmp_path: Path) -> None:
    with (
        pytest.raises(InterruptedError, match="cancelled"),
        stage_download(tmp_path, b"zip") as file,
    ):
        assert file.read(1) == b"z"
        raise InterruptedError("cancelled")
    assert list((tmp_path / BUNDLE_DIRECTORY).iterdir()) == []


def test_linked_download_directory_is_refused(tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir(mode=0o700)
    (tmp_path / BUNDLE_DIRECTORY).symlink_to(target, target_is_directory=True)
    with pytest.raises(OSError), stage_download(tmp_path, b"zip"):
        pytest.fail("accepted a symlinked download directory")
    assert list(target.iterdir()) == []


def test_startup_sweep_removes_only_known_archive_names(tmp_path: Path) -> None:
    assert remove_abandoned_bundles(tmp_path) == 0
    directory = tmp_path / BUNDLE_DIRECTORY
    directory.mkdir(mode=0o700)
    for name in ("b" * 32 + ".stage", "c" * 32 + ".zip", "keep.txt"):
        (directory / name).write_bytes(b"fixture")
    linked = directory / ("d" * 32 + ".zip")
    linked.symlink_to(directory / "keep.txt")
    assert remove_abandoned_bundles(tmp_path) == 2
    assert {item.name for item in directory.iterdir()} == {"keep.txt", linked.name}


def test_failed_write_leaves_neither_a_stage_nor_a_published_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def write_partial(file: FileIO, data: bytes) -> None:
        file.write(data[:2])
        raise OSError("write failed")

    monkeypatch.setattr("maxd.diagnostics.download_files._write_all", write_partial)
    with pytest.raises(OSError, match="write failed"), stage_download(tmp_path, b"zip"):
        pytest.fail("published a partial file")
    assert list((tmp_path / BUNDLE_DIRECTORY).iterdir()) == []


def test_directory_with_wider_permissions_is_not_used(tmp_path: Path) -> None:
    target = tmp_path / BUNDLE_DIRECTORY
    target.mkdir(mode=0o755)
    target.chmod(0o755)
    with pytest.raises(PermissionError, match="private"), stage_download(tmp_path, b"zip"):
        pytest.fail("accepted a non-private directory")
    assert list(target.iterdir()) == []
