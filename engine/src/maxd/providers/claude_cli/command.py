"""The CLI invocation, the prompt and the version check of the claude-subscription provider.

Moved out of ``parse`` unchanged (task 549); ``parse`` re-exports these names, so every
caller keeps importing them from there.
"""

import json
import re
from collections.abc import Sequence
from pathlib import Path

from maxd.model_choice import ModelChoice, choice_arguments
from maxd.providers.base import ChatMessage
from maxd.providers.claude_cli.names import (
    DISALLOWED_BUILT_INS,
    MCP_TOKEN_ENV,
    MCP_WAIT_MS,
    TOOL_SEARCH_TOOL,
)

#: The oldest CLI Max trusts: 2.1.7 is where MCP tool search became the default, which is
#: what keeps the rarely used definitions deferred (task 343); an older CLI would load all
#: of them upfront or reject ``ToolSearch`` in ``--tools``, so it is refused instead of
#: running on a slower prompt. The 2.x stream-json output is what the parser is built and
#: tested against (the owner's installed CLI is 2.1.337); see ``parse_cli_version``.
MINIMUM_CLAUDE_VERSION: tuple[int, int, int] = (2, 1, 7)

_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def parse_cli_version(output: str) -> tuple[int, int, int] | None:
    """The first dotted triple in ``claude --version`` output, or ``None`` when it has none.

    The real CLI prints ``2.1.337 (Claude Code)``; anything without a triple (a broken
    install, a stand-in executable) is unparseable and the caller decides what to do.
    """
    match = _VERSION_RE.search(output)
    if match is None:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def format_cli_version(version: tuple[int, int, int]) -> str:
    """A dotted triple back to the ``2.1.337`` form the CLI itself prints."""
    return ".".join(str(part) for part in version)


def build_command(
    executable: Path,
    system_prompt_file: Path,
    mcp_url: str | None,
    choice: ModelChoice,
    stream_json_input: bool = False,
) -> list[str]:
    """The CLI invocation: print mode, streamed JSON with partial messages, Max's own system
    prompt from a private file (never argv, where any local process could read
    SOUL and MEMORY), none of the CLI's own working tools, no settings from the owner's
    Claude Code setup, and no saved session. The prompt itself goes to stdin;
    ``stream_json_input`` makes stdin one JSON user message, which a run with
    an attached image or PDF needs (a plain prompt carries text only).

    Every tool the model acts with is Max's, over MCP: web search included, so its
    results pass Max's gate and taint hook (task 351), and the CLI's ``WebSearch``
    is never in ``--tools`` and is denied by ``--disallowedTools`` besides. The only
    built-in is ``ToolSearch`` (see
    :data:`TOOL_SEARCH_TOOL`), for a run with Max's MCP tools, so the rarely used
    definitions stay deferred out of the prompt; it is both made available
    (``--tools``) and allowed (``--allowedTools``), since print mode denies any tool
    that is not allowed. A tool-free run gets ``--tools ""``: no tool at all.
    The run's model and effort are flags of their own: an unset one is left to the CLI.
    """
    tools = [TOOL_SEARCH_TOOL] if mcp_url is not None else []
    command = [
        str(executable),
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        *choice_arguments(choice),
        "--system-prompt-file",
        str(system_prompt_file),
        "--tools",
        ",".join(tools),
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--no-session-persistence",
        "--disallowedTools",
        ",".join(DISALLOWED_BUILT_INS),
    ]
    if stream_json_input:
        command.extend(["--input-format", "stream-json"])
    allowed: list[str] = list(tools)
    if mcp_url is not None:
        config = {
            "mcpServers": {
                "max": {
                    "type": "http",
                    "url": mcp_url,
                    "timeout": MCP_WAIT_MS,
                    "headers": {"Authorization": f"Bearer ${{{MCP_TOKEN_ENV}}}"},
                }
            }
        }
        command.extend(["--mcp-config", json.dumps(config)])
        allowed.insert(0, "mcp__max__*")
    if allowed:
        command.extend(["--allowedTools", ",".join(allowed)])
    return command


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_prompt(messages: Sequence[ChatMessage]) -> str:
    """One prompt from the conversation: earlier turns as a tagged transcript, then the
    latest user message as is. The CLI keeps no session, so the history travels each time.

    Raises ``ValueError`` when the conversation does not end with a user message.
    """
    if not messages or messages[-1].role != "user":
        raise ValueError("the conversation must end with a user message")
    latest: str = messages[-1].text
    earlier: Sequence[ChatMessage] = messages[:-1]
    if not earlier:
        return latest
    turns: str = "\n".join(
        f'<message role="{message.role}">{_escape(message.text)}</message>' for message in earlier
    )
    return f"<conversation_history>\n{turns}\n</conversation_history>\n\n{latest}"
