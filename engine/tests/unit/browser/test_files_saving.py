"""Unit tests: screenshots and downloads never overwrite or vanish (task 746).

Found by dot's audit of main d7a237a5 (msg 6878, finding 2): screenshots
were named by count, so deleting one made the next save overwrite a
later screenshot, and a save that failed after the download (a full
disk) raised past the notice path, so the run was told nothing.
"""

import asyncio
import errno
from pathlib import Path
from typing import cast

from playwright.async_api import Download, Page
from playwright.async_api import Error as PlaywrightError

from maxd.browser.driver.files import RunFiles
from maxd.browser.driver.types import BrowserConfig

_RUN = "run-746"


def _files(tmp_path: Path, notes: list[str]) -> RunFiles:
    config = BrowserConfig(profile_dir=tmp_path / "profile", runs_dir=tmp_path / "runs")
    return RunFiles(config, lambda _, note: notes.append(note))


class _DownloadFixture:
    url = "https://example.test/report.csv"
    suggested_filename = "report.csv"

    def __init__(self, source: Path, error: Exception | None = None) -> None:
        self.source = source
        self.error = error
        self.deleted = False

    async def path(self) -> Path:
        return self.source

    async def failure(self) -> None:
        return None

    async def save_as(self, path: Path) -> None:
        if self.error is not None:
            path.write_bytes(b"partial")
            raise self.error
        path.write_bytes(self.source.read_bytes())

    async def delete(self) -> None:
        self.deleted = True


def _save(files: RunFiles, download: _DownloadFixture) -> None:
    page = cast(Page, object())
    asyncio.run(
        files._save(_RUN, page, cast(Download, download), "report.csv", None)  # pyright: ignore[reportPrivateUsage]
    )


def test_a_screenshot_after_a_deletion_never_overwrites_a_later_one(tmp_path: Path) -> None:
    """Task 746: save 1 and 2, delete 1, and the next save overwrote 2."""
    files = _files(tmp_path, [])
    first = files.save_screenshot(_RUN, b"first")
    second = files.save_screenshot(_RUN, b"second")
    first.unlink()

    third = files.save_screenshot(_RUN, b"third")

    assert second.read_bytes() == b"second"
    assert third != second
    assert third.read_bytes() == b"third"


def test_a_download_never_overwrites_the_file_already_kept(tmp_path: Path) -> None:
    files = _files(tmp_path, [])
    folder = files.downloads_dir(_RUN)
    folder.mkdir(parents=True)
    (folder / "report.csv").write_bytes(b"kept")
    source = tmp_path / "browser-download"
    source.write_bytes(b"new")

    _save(files, _DownloadFixture(source))

    assert (folder / "report.csv").read_bytes() == b"kept"
    assert (folder / "report (1).csv").read_bytes() == b"new"


def test_a_full_disk_after_the_download_is_one_error_and_keeps_nothing(tmp_path: Path) -> None:
    """Task 746: the save failure used to escape with no notice at all."""
    notes: list[str] = []
    files = _files(tmp_path, notes)
    source = tmp_path / "browser-download"
    source.write_bytes(b"report")
    download = _DownloadFixture(source, OSError(errno.ENOSPC, "No space left on device"))

    _save(files, download)

    assert len(notes) == 1
    assert "did not finish" in notes[0] and "kept nothing" in notes[0]
    assert list(files.downloads_dir(_RUN).iterdir()) == []
    assert download.deleted


def test_a_browser_save_failure_is_one_error_and_keeps_nothing(tmp_path: Path) -> None:
    notes: list[str] = []
    files = _files(tmp_path, notes)
    source = tmp_path / "browser-download"
    source.write_bytes(b"report")
    download = _DownloadFixture(source, PlaywrightError("save failed"))

    _save(files, download)

    assert len(notes) == 1
    assert "did not finish" in notes[0] and "kept nothing" in notes[0]
    assert list(files.downloads_dir(_RUN).iterdir()) == []
    assert download.deleted
