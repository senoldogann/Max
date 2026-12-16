"""Map observed health probe failures to inert, owner-readable next steps."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from maxd.claude_updates import ClaudeUpdateStatus

type Check = Literal["claude_installed_version", "claude_published_version"]
type Advice = tuple[str, str, str]

_CLI_COMMAND = "In Terminal on the Mac, run the configured Claude executable with --version."
_RELEASE_PAGE = "Open https://github.com/anthropics/claude-code/releases/latest in your browser."
_HTTP_REASON = re.compile(r"http_([1-5][0-9]{2})")


@dataclass(frozen=True, slots=True)
class RepairProposal:
    check: Check
    proposal: str
    reason: str
    owner_step: str


_CLI_IDENTITY: Advice = (
    "verify_cli_identity",
    "The configured executable did not print a recognizable short Claude Code version.",
    f"{_CLI_COMMAND} Confirm the path points to Claude Code, not an installer or another program.",
)
_INSTALLED: dict[str, Advice] = {
    "not_installed": (
        "find_cli",
        "Max found no Claude Code executable at its configured path or on its PATH.",
        "In Terminal, run command -v claude and compare the result with Max's configured "
        "MAX_CLAUDE_PATH, if set. If it is missing, use the official installation guide.",
    ),
    "cli_unavailable": (
        "check_cli_path",
        "Max found a path but could not start the executable.",
        f"{_CLI_COMMAND} If it cannot start, verify the path to your existing installation.",
    ),
    "cli_timeout": (
        "check_cli_stall",
        "The executable did not return a version before the timeout.",
        f"{_CLI_COMMAND} If it hangs, press Control-C before trying again.",
    ),
    "cli_failed": (
        "inspect_cli_version",
        "The executable exited unsuccessfully while checking its version.",
        f"{_CLI_COMMAND} Read the error shown there before deciding what to change.",
    ),
    "invalid_version": _CLI_IDENTITY,
    "output_too_large": _CLI_IDENTITY,
}
_INSTALLED_FALLBACK: Advice = (
    "review_installed_check",
    "Max could not determine the installed Claude Code version.",
    _CLI_COMMAND,
)

_RELEASE_METADATA: Advice = (
    "verify_release_metadata",
    "The public release did not contain usable version metadata.",
    f"{_RELEASE_PAGE} Compare the release tag with the installed version in the report.",
)
_RELEASE_CONNECTION: Advice = (
    "check_release_connection",
    "Max could not reach the public release information within the check's limits.",
    f"{_RELEASE_PAGE} If it loads, rerun maxd --health-report.",
)
_PUBLISHED: dict[str, Advice] = {
    "release_timeout": _RELEASE_CONNECTION,
    "release_unavailable": _RELEASE_CONNECTION,
    "invalid_release": _RELEASE_METADATA,
    "invalid_version": _RELEASE_METADATA,
    "response_too_large": _RELEASE_METADATA,
    "unsupported_encoding": _RELEASE_METADATA,
}
_RELEASE_FALLBACK: Advice = (
    "review_release_check",
    "Max could not verify the latest published Claude Code version.",
    _RELEASE_PAGE,
)


def _published_advice(error: str) -> Advice:
    if advice := _PUBLISHED.get(error):
        return advice
    match = _HTTP_REASON.fullmatch(error)
    if match is None:
        return _RELEASE_FALLBACK
    status = int(match[1])
    if status == 429:
        return (
            "wait_for_release_limit",
            "The public release service rate-limited the check.",
            f"{_RELEASE_PAGE} Wait before running the health command again.",
        )
    if status in {401, 403}:
        return (
            "check_release_access",
            "The public release endpoint refused the request.",
            f"{_RELEASE_PAGE} Check whether it opens normally without adding credentials to Max.",
        )
    if status == 404 or 300 <= status < 400:
        return (
            "verify_published_release",
            "The expected public release was not available at the checked URL.",
            f"{_RELEASE_PAGE} Check whether a release is shown before comparing versions.",
        )
    if 500 <= status < 600:
        return (
            "retry_release_service",
            "The public release service returned a server error.",
            f"{_RELEASE_PAGE} Rerun maxd --health-report once the release page is available.",
        )
    return _RELEASE_FALLBACK


def repair_proposals(status: ClaudeUpdateStatus | None) -> tuple[RepairProposal, ...]:
    """One proposal per failed probe, never for a run count or ordinary version mismatch."""
    if status is None:
        return ()
    result: list[RepairProposal] = []
    if status.installed_error is not None:
        advice = _INSTALLED.get(status.installed_error, _INSTALLED_FALLBACK)
        result.append(RepairProposal("claude_installed_version", *advice))
    if status.latest_error is not None:
        result.append(
            RepairProposal("claude_published_version", *_published_advice(status.latest_error))
        )
    return tuple(result)
