"""The CLI's own web tools are denied, not only left out of ``--tools`` (task 351)."""

from pathlib import Path

import pytest

from maxd.model_choice import CLI_DEFAULT
from maxd.providers.claude_cli import build_command


@pytest.mark.parametrize("mcp_url", [None, "http://127.0.0.1:8770/mcp"])
def test_the_cli_web_tools_are_denied_as_well_as_left_out(mcp_url: str | None) -> None:
    """review-525-r1 (finding 5): only the ``--tools`` allowlist kept the CLI's WebSearch
    and WebFetch out, so a CLI that stopped treating it as exhaustive would let a search
    bypass Max's gate. ``Agent`` stays allowed: sub-agents run through it."""
    command = build_command(
        Path("/opt/homebrew/bin/claude"), Path("/data/.system-prompt-1.txt"), mcp_url, CLI_DEFAULT
    )
    offered = command[command.index("--tools") + 1].split(",")
    denied = command[command.index("--disallowedTools") + 1].split(",")
    assert "WebSearch" not in offered
    assert "WebFetch" not in offered
    assert denied == ["WebSearch", "WebFetch"]
    assert "Agent" not in denied
    assert "Task" not in denied
