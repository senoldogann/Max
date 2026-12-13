"""Unit tests: download names and sizes (task 257)."""

import pytest

from maxd.browser.driver.files_logic import (
    clip_to_viewport,
    format_size,
    safe_file_name,
    unique_name,
)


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


def test_an_element_box_is_clipped_to_the_viewport() -> None:
    """A 5000 px tall element is shot as its visible part only (task 327)."""
    assert clip_to_viewport((8, 0, 120, 60), 1280, 800) == (8, 0, 120, 60)
    assert clip_to_viewport((8, -2100, 120, 5000), 1280, 800) == (8, 0, 120, 800)
    assert clip_to_viewport((-10, 750, 120, 100), 1280, 800) == (0, 750, 110, 50)
    assert clip_to_viewport((0, 900, 120, 60), 1280, 800) is None
    assert clip_to_viewport((1300, 0, 120, 60), 1280, 800) is None
