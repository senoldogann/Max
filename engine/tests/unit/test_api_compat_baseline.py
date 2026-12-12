"""Unit tests: the contract gate baseline header line (task 365,
PR #333 re-check round 4). The pure line builder is what the
pytest_report_header hook prints; the hook itself only feeds it
the selection outcome and never raises."""

from support.api_compat_baseline import baseline_header_line


def test_the_header_line_names_the_chosen_tag_and_api() -> None:
    """Round-4 finding 1: on a green run the baseline tag was not
    in the CI log, because pytest hides a passing test's print
    output; the header line is printed on every run."""
    assert (
        baseline_header_line("stable-20261212", 3)
        == "contract gate baseline: stable-20261212 (API 3)"
    )


def test_the_header_line_says_none_without_a_stable_tag() -> None:
    assert baseline_header_line(None, None) == "contract gate baseline: none"


def test_the_header_line_carries_the_selection_error() -> None:
    """A tag the selection refuses: the line carries the error
    text naming it, and the hook does not raise; the gate test is
    what fails."""
    reason = "stable-test is not a stable-YYYYMMDD[-N] tag; rename or delete it"
    assert baseline_header_line(None, None, reason) == f"contract gate baseline: {reason}"
