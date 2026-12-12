"""Unit tests: which upload paths go as web browsing, ask, or are refused (tasks 257, 327)."""

from pathlib import Path

import pytest

from maxd.agent.tools.upload_plan import (
    NamedFile,
    UploadPlan,
    UploadRoots,
    name_files,
    sort_upload,
    upload_refusal,
)

_DATA = Path("/Users/owner/Library/Application Support/Max")
_DOWNLOADS = _DATA / "runs" / "run-1" / "downloads"
_HOME = Path("/Users/owner")
_ROOTS = UploadRoots(_DOWNLOADS, _HOME / "Downloads", _DATA)


def _file(path: Path) -> NamedFile:
    return NamedFile(path, path)


def test_bare_names_are_the_run_downloads_and_paths_are_absolute() -> None:
    named = name_files(["a.csv", "~/Documents/cv.pdf", "/tmp/x/../y.txt"], _DOWNLOADS, _HOME)
    assert named == (_DOWNLOADS / "a.csv", _HOME / "Documents" / "cv.pdf", Path("/tmp/y.txt"))
    relative = name_files(["Documents/cv.pdf"], _DOWNLOADS, _HOME)
    assert isinstance(relative, str) and "absolute path" in relative
    assert isinstance(name_files(["a\x00b"], _DOWNLOADS, _HOME), str)


def test_the_run_downloads_and_owner_downloads_go_as_web_browsing() -> None:
    mine = _DOWNLOADS / "report.csv"
    theirs = _HOME / "Downloads" / "invoice.pdf"
    plan = sort_upload([_file(mine), _file(theirs)], _ROOTS)
    assert plan == UploadPlan((mine, theirs), ())


def test_any_other_file_is_a_send_on_its_own() -> None:
    cv = _HOME / "Documents" / "cv.pdf"
    assert sort_upload([_file(cv)], _ROOTS) == UploadPlan((), (cv,))
    mixed = sort_upload([_file(_DOWNLOADS / "a.csv"), _file(cv)], _ROOTS)
    assert isinstance(mixed, str) and "one file per call" in mixed
    long = sort_upload([_file(Path("/" + "d" * 300))], _ROOTS)
    assert isinstance(long, str) and "280 characters" in long


@pytest.mark.parametrize(
    "path",
    [
        _HOME / ".ssh" / "id_ed25519",
        _HOME / ".zshrc",
        _HOME / "Downloads" / ".env",
        _DOWNLOADS / ".secret",
        _HOME / "code" / ".git" / "config",
    ],
)
def test_hidden_files_and_folders_are_refused(path: Path) -> None:
    refused = upload_refusal(_file(path), _ROOTS)
    assert refused is not None and "hidden" in refused


@pytest.mark.parametrize(
    "path",
    [
        _DATA / "maxd.sqlite3",
        _DATA / "settings.json",
        _DATA / "runs" / "run-2" / "downloads" / "theirs.csv",
        _DATA / "runs" / "run-1" / "screenshots" / "screenshot-1.png",
        _DATA / "chrome-profile" / "Default" / "Cookies",
    ],
)
def test_max_data_is_refused_except_the_run_downloads(path: Path) -> None:
    refused = upload_refusal(_file(path), _ROOTS)
    assert refused is not None and "data folder" in refused
    assert upload_refusal(_file(_DOWNLOADS / "report.csv"), _ROOTS) is None


def test_a_link_out_of_the_allowed_folders_is_refused() -> None:
    link = NamedFile(_HOME / "Downloads" / "notes.txt", _HOME / "Documents" / "taxes.pdf")
    refused = upload_refusal(link, _ROOTS)
    assert refused is not None and "link" in refused
    # A link whose target is Max's data is refused as Max's data, not followed.
    database = NamedFile(_HOME / "Downloads" / "db", _DATA / "maxd.sqlite3")
    refused_data = upload_refusal(database, _ROOTS)
    assert refused_data is not None and "data folder" in refused_data
    hidden = NamedFile(_HOME / "Downloads" / "key", _HOME / ".ssh" / "id_ed25519")
    refused_hidden = upload_refusal(hidden, _ROOTS)
    assert refused_hidden is not None and "hidden" in refused_hidden


def test_a_link_inside_the_allowed_folders_goes_by_its_target() -> None:
    target = _HOME / "Downloads" / "real.pdf"
    link = NamedFile(_HOME / "Documents" / "alias.pdf", target)
    assert upload_refusal(link, _ROOTS) is None
    assert sort_upload([link], _ROOTS) == UploadPlan((target,), ())


def test_a_name_that_climbs_out_of_the_run_folder_is_judged_where_it_lands() -> None:
    named = name_files([str(_DOWNLOADS / ".." / ".." / ".." / "maxd.sqlite3")], _DOWNLOADS, _HOME)
    assert named == (_DATA / "maxd.sqlite3",)
    refused = upload_refusal(_file(_DATA / "maxd.sqlite3"), _ROOTS)
    assert refused is not None and "data folder" in refused
