"""Unit tests: the contract gate baseline header line (task 365,
PR #333 re-check rounds 4 and 5). ``header_line_for`` is what the
pytest_report_header hook prints for a list of stable tags; it
chooses with the gate's own selection and never raises."""

import subprocess
from pathlib import Path

from pytest import MonkeyPatch

from maxd.json_types import JsonObject
from support import api_compat_baseline as _baseline
from support.api_compat_baseline import (
    NO_BASELINE_LINE,
    chosen_baseline_line,
    header_line_for,
    list_stable_tags,
    unreadable_baseline_line,
)


def _api_seven(tag: str) -> tuple[JsonObject, int]:
    return {"read_from": tag}, 7


def _unreadable(tag: str) -> tuple[JsonObject, int]:
    raise AssertionError(f"cannot read engine/openapi.json at {tag}")


def test_the_header_line_names_the_chosen_tag_and_api() -> None:
    """Round-4 finding 1: on a green run the baseline tag was not
    in the CI log, because pytest hides a passing test's print
    output; the header line is printed on every run."""
    assert (
        chosen_baseline_line("stable-20261212", 3)
        == "contract gate baseline: stable-20261212 (API 3)"
    )


def test_the_header_names_the_tag_the_gate_would_choose() -> None:
    """Round-5 finding 2: the newest tag by date then counter, not
    the first listed, with the API its baseline reports."""
    tags = ["stable-20261212", "stable-20261213-2", "stable-20261213"]
    assert header_line_for(tags, _api_seven) == "contract gate baseline: stable-20261213-2 (API 7)"


def test_the_header_line_says_none_without_a_stable_tag() -> None:
    assert header_line_for([], _api_seven) == NO_BASELINE_LINE == "contract gate baseline: none"


def test_the_header_line_carries_the_selection_error() -> None:
    """A tag the selection refuses: the line carries the error
    text naming it, and the hook does not raise; the gate test is
    what fails."""
    line = header_line_for(["stable-20261212", "stable-test"], _api_seven)
    assert line.startswith("contract gate baseline: stable-test is not a stable-YYYYMMDD[-N] tag")


def test_the_header_line_carries_an_unreadable_baseline() -> None:
    assert header_line_for(["stable-20261212"], _unreadable) == unreadable_baseline_line(
        "cannot read engine/openapi.json at stable-20261212"
    )


def test_git_output_is_read_as_utf8(monkeypatch: MonkeyPatch) -> None:
    """Task 472 item 4: git output is decoded as UTF-8 explicitly,
    not in whatever encoding the locale names, so a tag file that
    is not UTF-8 fails the same way on every machine."""
    encodings: list[str] = []

    def fake_run(
        command: list[str],
        *,
        cwd: Path,
        capture_output: bool,
        text: bool,
        encoding: str,
        check: bool,
        env: dict[str, str],
    ) -> subprocess.CompletedProcess[str]:
        encodings.append(encoding)
        return subprocess.CompletedProcess(args=command, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(_baseline.subprocess, "run", fake_run)
    _ = list_stable_tags()
    assert encodings == ["utf-8"]
