"""Unit tests: download names, sizes and upload paths (task 257)."""

from pathlib import Path

import pytest

from maxd.agent.tools.upload_plan import UploadPlan, plan_upload
from maxd.browser.driver.files_logic import format_size, safe_file_name, unique_name

_DOWNLOADS = Path("/data/runs/run-1/downloads")
_HOME = Path("/Users/owner")


@pytest.mark.parametrize(
    ("suggested", "expected"),
    [
        ("report.csv", "report.csv"),
        ("../../.ssh/authorized_keys", "authorized_keys"),
        ("..\\..\\evil.exe", "evil.exe"),
        (".hidden", "hidden"),
        ("a\x00b:c\nd.txt", "a_b_c_d.txt"),
        ("..", "download"),
        ("", "download"),
        ("x" * 300 + ".pdf", "x" * 116 + ".pdf"),
    ],
)
def test_a_page_suggested_name_becomes_one_safe_file_name(suggested: str, expected: str) -> None:
    assert safe_file_name(suggested) == expected


def test_a_taken_name_gets_the_next_number_before_its_extension() -> None:
    taken = frozenset({"report.csv", "report (1).csv", "notes"})
    assert unique_name("report.csv", taken) == "report (2).csv"
    assert unique_name("notes", taken) == "notes (1)"
    assert unique_name("new.csv", taken) == "new.csv"


def test_sizes_read_like_people_say_them() -> None:
    assert format_size(1) == "1 byte"
    assert format_size(512) == "512 bytes"
    assert format_size(1226) == "1.2 KB"
    assert format_size(200 * 1024 * 1024) == "200.0 MB"


def test_bare_names_are_run_files_and_paths_are_others() -> None:
    plan = plan_upload(["a.csv", "b (1).pdf"], _DOWNLOADS, _HOME)
    assert plan == UploadPlan((_DOWNLOADS / "a.csv", _DOWNLOADS / "b (1).pdf"), ())
    inside = plan_upload([str(_DOWNLOADS / "a.csv")], _DOWNLOADS, _HOME)
    assert inside == UploadPlan((_DOWNLOADS / "a.csv",), ())
    home = plan_upload(["~/Documents/cv.pdf"], _DOWNLOADS, _HOME)
    assert home == UploadPlan((), (_HOME / "Documents" / "cv.pdf",))


@pytest.mark.parametrize(
    "entry",
    [
        str(_DOWNLOADS / ".." / "screenshots" / "screenshot-1.png"),
        str(_DOWNLOADS / ".." / ".." / ".." / "maxd.sqlite3"),
        "..",
        str(_DOWNLOADS),
    ],
)
def test_a_name_that_climbs_out_of_the_run_folder_is_not_the_runs_own(entry: str) -> None:
    plan = plan_upload([entry], _DOWNLOADS, _HOME)
    assert isinstance(plan, UploadPlan)
    assert plan.run_files == ()
    assert len(plan.other_files) == 1


def test_an_upload_that_needs_approval_names_one_file_by_a_whole_path() -> None:
    mixed = plan_upload(["a.csv", "/Users/owner/cv.pdf"], _DOWNLOADS, _HOME)
    assert isinstance(mixed, str) and "one file per call" in mixed
    relative = plan_upload(["Documents/cv.pdf"], _DOWNLOADS, _HOME)
    assert isinstance(relative, str) and "absolute path" in relative
    long = plan_upload(["/" + "d" * 300], _DOWNLOADS, _HOME)
    assert isinstance(long, str) and "280 characters" in long
