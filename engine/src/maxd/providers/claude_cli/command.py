"""The CLI invocation, the prompt and the version check of the claude-subscription provider.

Moved out of ``parse`` unchanged (task 549); ``parse`` re-exports these names, so every
caller keeps importing them from there.
"""

import json
import re
from collections.abc import Sequence
from pathlib import Path

from maxd.agent.prompt_claude import SUB_AGENT_DESCRIPTION, SUB_AGENT_PROMPT, SUB_AGENT_TYPE
from maxd.model_choice import ModelChoice, choice_arguments
from maxd.providers.base import ChatMessage
from maxd.providers.claude_cli.names import (
    DISALLOWED_BUILT_INS,
    MCP_TOKEN_ENV,
    MCP_WAIT_MS,
    SUBAGENT_TOOL,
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


#: The CLI's own sub-agent types (2.1.347), all denied: each runs on a coding-assistant
#: prompt with none of Max's safety rules. ``fork`` would inherit Max's context, but it
#: is denied too, so ``max-worker`` stays the one type. Leaving out ``subagent_type``
#: means ``general-purpose``, so that is denied as well.
CLI_SUB_AGENT_TYPES = (
    "general-purpose",
    "Explore",
    "Plan",
    "claude",
    "claude-code-guide",
    "fork",
    "statusline-setup",
)
#: ``isolation: "remote"`` would launch the worker in Anthropic's cloud, outside Max's
#: process, its tools and its gate. CLI 2.1.347 matches the parameter in a deny rule:
#: checked against a mock API, the call was refused with "Permission to use Agent with
#: isolation:remote has been denied." (found in review 529 r2).
REMOTE_ISOLATION_RULE = f"{SUBAGENT_TOOL}(isolation:remote)"


def sub_agent_definition() -> str:
    """The ``--agents`` JSON that makes ``max-worker`` the one sub-agent type a run defines.

    It carries Max's safety rules as its prompt (a CLI sub-agent never sees Max's own
    prompt) and no ``Agent`` tool, so a worker cannot start a worker (found in review
    529 r2).
    """
    definition = {
        SUB_AGENT_TYPE: {
            "description": SUB_AGENT_DESCRIPTION,
            "prompt": SUB_AGENT_PROMPT,
            "disallowedTools": [SUBAGENT_TOOL],
        }
    }
    return json.dumps(definition)


def sub_agent_denials() -> list[str]:
    """The ``--disallowedTools`` rules that deny every built-in sub-agent type and remote
    isolation (found in reviews 529 r1 and 529 r2), so ``max-worker`` is the only type a
    run may start. An allow rule pinned to ``Agent(max-worker)`` would be the tighter
    form, but CLI 2.1.347 does not honour it in ``--allowedTools``: checked against a
    mock API, ``general-purpose`` still ran, while the deny rules refused it.
    """
    return [f"{SUBAGENT_TOOL}({kind})" for kind in CLI_SUB_AGENT_TYPES] + [REMOTE_ISOLATION_RULE]


def _mcp_config(mcp_url: str) -> str:
    """Max's one MCP server; the bearer comes from the child's environment, never argv."""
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
    return json.dumps(config)


def build_command(
    executable: Path,
    system_prompt_file: Path,
    mcp_url: str | None,
    choice: ModelChoice,
    stream_json_input: bool = False,
    *,
    built_in_tools: Sequence[str] = (),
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
    ``built_in_tools`` names any other built-in the run may use, made available and
    allowed the same way: only ``Agent`` (task 547), for a run with Max's tools, which
    gets ``max-worker`` as its one sub-agent type (see :func:`sub_agent_definition`).
    """
    tools = [TOOL_SEARCH_TOOL] if mcp_url is not None else []
    tools.extend(tool for tool in built_in_tools if tool not in tools)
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
    ]
    if stream_json_input:
        command.extend(["--input-format", "stream-json"])
    denied: list[str] = list(DISALLOWED_BUILT_INS)
    if SUBAGENT_TOOL in tools:
        command.extend(["--agents", sub_agent_definition()])
        denied.extend(sub_agent_denials())
    command.extend(["--disallowedTools", ",".join(denied)])
    allowed = list(tools)
    if mcp_url is not None:
        command.extend(["--mcp-config", _mcp_config(mcp_url)])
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
