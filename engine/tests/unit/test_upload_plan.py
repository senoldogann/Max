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
_ROOTS = UploadRoots(_DOWNLOADS, _DATA)


def _file(path: Path, size: int = 0) -> NamedFile:
    return NamedFile(path, path, size, 0, 0)


def test_bare_names_are_the_run_downloads_and_paths_are_absolute() -> None:
    named = name_files(["a.csv", "~/Documents/cv.pdf", "/tmp/x/../y.txt"], _DOWNLOADS, _HOME)
    assert named == (_DOWNLOADS / "a.csv", _HOME / "Documents" / "cv.pdf", Path("/tmp/y.txt"))
    relative = name_files(["Documents/cv.pdf"], _DOWNLOADS, _HOME)
    assert isinstance(relative, str) and "absolute path" in relative
    assert isinstance(name_files(["a\x00b"], _DOWNLOADS, _HOME), str)


def test_only_the_run_downloads_go_as_web_browsing() -> None:
    mine = _DOWNLOADS / "report.csv"
    assert sort_upload([_file(mine)], _ROOTS) == UploadPlan((_file(mine),), ())
    # The owner's Downloads is a send like any other file (task 327).
    theirs = _HOME / "Downloads" / "invoice.pdf"
    assert sort_upload([_file(theirs)], _ROOTS) == UploadPlan((), (_file(theirs),))


def test_any_other_file_is_a_send_on_its_own() -> None:
    cv = _HOME / "Documents" / "cv.pdf"
    assert sort_upload([_file(cv)], _ROOTS) == UploadPlan((), (_file(cv),))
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


def test_a_data_folder_spelled_in_another_case_is_still_refused() -> None:
    """The bug (task 327): the Mac disk is case-insensitive, but the checks compared text.

    ``resolve`` keeps the case the model wrote, so both the named and the
    resolved path spell the data folder in lowercase here, as the adapter
    returned them before the fix.
    """
    lower = Path("/users/owner/library/application support/max/chrome-profile/default/cookies")
    refused = upload_refusal(NamedFile(lower, lower, 0, 0, 0), _ROOTS)
    assert refused is not None and "data folder" in refused


def test_a_hidden_file_named_in_another_case_is_still_refused() -> None:
    """A hidden file stays hidden whatever case the path is spelled in (task 327)."""
    lower = Path("/users/owner/.ssh/id_ed25519")
    refused = upload_refusal(NamedFile(lower, lower, 0, 0, 0), _ROOTS)
    assert refused is not None and "hidden" in refused


def test_a_link_inside_an_allowed_folder_is_judged_by_its_target() -> None:
    """A link is a send when its target is one, not refused for being a link (task 327)."""
    link = NamedFile(_HOME / "Downloads" / "notes.txt", _HOME / "Documents" / "taxes.pdf", 17, 0, 0)
    assert upload_refusal(link, _ROOTS) is None
    assert sort_upload([link], _ROOTS) == UploadPlan((), (link,))
    # A link whose target is Max's data is refused as Max's data, not followed.
    database = NamedFile(_HOME / "Downloads" / "db", _DATA / "maxd.sqlite3", 0, 0, 0)
    refused_data = upload_refusal(database, _ROOTS)
    assert refused_data is not None and "data folder" in refused_data
    hidden = NamedFile(_HOME / "Downloads" / "key", _HOME / ".ssh" / "id_ed25519", 0, 0, 0)
    refused_hidden = upload_refusal(hidden, _ROOTS)
    assert refused_hidden is not None and "hidden" in refused_hidden


def test_a_link_to_the_run_downloads_goes_as_web_browsing() -> None:
    target = _DOWNLOADS / "real.pdf"
    link = NamedFile(_HOME / "Documents" / "alias.pdf", target, 0, 0, 0)
    assert upload_refusal(link, _ROOTS) is None
    assert sort_upload([link], _ROOTS) == UploadPlan((link,), ())


def test_a_name_that_climbs_out_of_the_run_folder_is_judged_where_it_lands() -> None:
    named = name_files([str(_DOWNLOADS / ".." / ".." / ".." / "maxd.sqlite3")], _DOWNLOADS, _HOME)
    assert named == (_DATA / "maxd.sqlite3",)
    refused = upload_refusal(_file(_DATA / "maxd.sqlite3"), _ROOTS)
    assert refused is not None and "data folder" in refused


@pytest.mark.parametrize(
    "entry",
    [
        "..",
        str(_DOWNLOADS),
    ],
)
def test_naming_a_folder_is_not_a_run_file(entry: str) -> None:
    """Bare ``..`` and the downloads folder itself (task 327): both land in Max's data folder."""
    named = name_files([entry], _DOWNLOADS, _HOME)
    assert isinstance(named, tuple) and len(named) == 1
    refused = upload_refusal(_file(named[0]), _ROOTS)
    assert refused is not None and "data folder" in refused


def test_a_composed_name_against_a_decomposed_root_is_still_judged() -> None:
    """The bug (task 327 review): folding compared case only, so an NFC
    name against the NFD spelling macOS stores did not match its root and
    a data-folder file could sort as a send instead of being refused."""
    import unicodedata

    data_nfd = Path(unicodedata.normalize("NFD", "/Users/owner/Library/Café/Max"))
    downloads_nfd = data_nfd / "runs" / "run-1" / "downloads"
    roots = UploadRoots(downloads_nfd, data_nfd)
    secret_nfc = Path(unicodedata.normalize("NFC", str(data_nfd / "maxd.sqlite3")))
    refused = upload_refusal(NamedFile(secret_nfc, secret_nfc, 0, 0, 0), roots)
    assert refused is not None and "data folder" in refused
    mine_nfc = Path(unicodedata.normalize("NFC", str(downloads_nfd / "report.csv")))
    plan = sort_upload([NamedFile(mine_nfc, mine_nfc, 0, 0, 0)], roots)
    assert isinstance(plan, UploadPlan) and len(plan.browsing_files) == 1
