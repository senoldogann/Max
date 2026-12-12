"""The ordering of the two approval modes and how a stored mode is read."""

import pytest

from maxd.schedules.models import ApprovalMode
from maxd.store.run_mode import stored_mode, stricter_mode


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("full_auto", "full_auto", "full_auto"),
        ("full_auto", "ask_risky", "ask_risky"),
        ("ask_risky", "full_auto", "ask_risky"),
        ("ask_risky", "ask_risky", "ask_risky"),
    ],
)
def test_stricter_mode(first: ApprovalMode, second: ApprovalMode, expected: ApprovalMode) -> None:
    assert stricter_mode(first, second) == expected


@pytest.mark.parametrize("value", [None, "", "never", "FULL_AUTO", 0, b"full_auto"])
def test_a_missing_or_unknown_stored_mode_counts_as_ask_risky(value: object) -> None:
    assert stored_mode(value) == "ask_risky"


def test_a_stored_mode_reads_as_itself() -> None:
    assert stored_mode("full_auto") == "full_auto"
    assert stored_mode("ask_risky") == "ask_risky"
