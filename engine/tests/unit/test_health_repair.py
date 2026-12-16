"""Task 619: observed probe failures yield advice, not a repair execution."""

from dataclasses import asdict

import pytest

from maxd.claude_updates import ClaudeUpdateStatus
from maxd.health_repair import repair_proposals


@pytest.mark.parametrize(
    ("error", "proposal"),
    [
        ("not_installed", "find_cli"),
        ("cli_unavailable", "check_cli_path"),
        ("cli_timeout", "check_cli_stall"),
        ("cli_failed", "inspect_cli_version"),
        ("output_too_large", "verify_cli_identity"),
        ("invalid_version", "verify_cli_identity"),
        ("future private path", "review_installed_check"),
    ],
)
def test_installed_probe_has_exactly_one_fixed_proposal(error: str, proposal: str) -> None:
    result = repair_proposals(ClaudeUpdateStatus(None, "2.1.3", None, installed_error=error))
    [item] = result
    assert item.check == "claude_installed_version"
    assert item.proposal == proposal
    assert item.reason and item.owner_step
    if error == "future private path":
        assert error not in str(asdict(item))


@pytest.mark.parametrize(
    ("error", "proposal"),
    [
        ("release_timeout", "check_release_connection"),
        ("release_unavailable", "check_release_connection"),
        ("http_401", "check_release_access"),
        ("http_403", "check_release_access"),
        ("http_429", "wait_for_release_limit"),
        ("http_404", "verify_published_release"),
        ("http_302", "verify_published_release"),
        ("http_503", "retry_release_service"),
        ("http_418", "review_release_check"),
        ("response_too_large", "verify_release_metadata"),
        ("unsupported_encoding", "verify_release_metadata"),
        ("invalid_release", "verify_release_metadata"),
        ("invalid_version", "verify_release_metadata"),
        ("http_403 somebody else's path", "review_release_check"),
    ],
)
def test_release_probe_has_exactly_one_fixed_proposal(error: str, proposal: str) -> None:
    result = repair_proposals(ClaudeUpdateStatus("2.1.3", None, None, latest_error=error))
    [item] = result
    assert item.check == "claude_published_version"
    assert item.proposal == proposal
    assert item.reason and item.owner_step
    assert "somebody else's path" not in str(asdict(item))


def test_healthy_outdated_and_unchecked_are_not_failures() -> None:
    assert repair_proposals(None) == ()
    assert repair_proposals(ClaudeUpdateStatus(None, None, None)) == ()
    assert repair_proposals(ClaudeUpdateStatus("2.1.1", "2.1.2", True)) == ()
    assert repair_proposals(ClaudeUpdateStatus("2.1.2", "2.1.2", False)) == ()


def test_two_failures_produce_one_proposal_each_in_probe_order() -> None:
    status = ClaudeUpdateStatus(None, None, None, "invalid_version", "invalid_version")
    assert [item.proposal for item in repair_proposals(status)] == [
        "verify_cli_identity",
        "verify_release_metadata",
    ]
