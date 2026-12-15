"""How the Claude CLI's ``tool_use`` blocks become Max's ``ToolCall`` events.

Split out of ``parse`` to keep it under the 400-line rule (task 547 merge with task 539).
"""

import json

from maxd.providers.base import ProviderEvent, ToolCall
from maxd.providers.claude_cli.agents import (
    MAIN_AGENT,
    SUBAGENT_TOOL_NAME,
    SUBAGENT_TOOLS,
    AgentRef,
    agent_type,
)
from maxd.providers.claude_cli.lines import JsonObject, content_blocks, json_object
from maxd.providers.claude_cli.names import TOOL_SEARCH_TOOL

#: The CLI's built-in tool names as Max's run events and apps name them: only its
#: sub-agent start, since web search is Max's own MCP tool (task 351).
BUILT_IN_TOOL_NAMES: dict[str, str] = dict.fromkeys(SUBAGENT_TOOLS, SUBAGENT_TOOL_NAME)
_MCP_PREFIX = "mcp__max__"


def tool_name(raw_name: object) -> str:
    """Max's name for a CLI tool, or ``""`` for one Max never offered: only Max's MCP tools
    and the built-ins in ``BUILT_IN_TOOL_NAMES`` are steps. Any other
    name (``ToolSearch``, or a ``Bash`` a sub-agent's prompt made it try, which the CLI
    refuses) is dropped: no activity kind names it (found in review 529 r1).
    """
    if not isinstance(raw_name, str):
        return ""
    if raw_name in BUILT_IN_TOOL_NAMES:
        return BUILT_IN_TOOL_NAMES[raw_name]
    return raw_name.removeprefix(_MCP_PREFIX) if raw_name.startswith(_MCP_PREFIX) else ""


def tool_call(
    block: JsonObject, agent: AgentRef = MAIN_AGENT, kind: str | None = None
) -> ToolCall | None:
    """One content block as ``agent``'s ``ToolCall``, or ``None`` when it is not a usable call."""
    if block.get("type") != "tool_use":
        return None
    call_id = block.get("id")
    name = tool_name(block.get("name"))
    # MCP receives proposal fields separately; never copy them to run events.
    arguments = None if name == "skill_propose" else json_object(block.get("input"))
    if isinstance(call_id, str) and call_id and name:
        arguments_json = json.dumps(arguments) if arguments is not None else None
        return ToolCall(call_id, name, arguments_json, agent.index, agent.depth, kind)
    return None


def started_type(call: ToolCall) -> str | None:
    """The ``subagent_type`` an ``Agent`` call asks for, as Max records it."""
    if call.name != SUBAGENT_TOOL_NAME or call.arguments_json is None:
        return None
    try:
        arguments = json_object(json.loads(call.arguments_json))
    except ValueError:
        return None
    return agent_type(arguments.get("subagent_type")) if arguments is not None else None


def tool_calls_of(line: JsonObject) -> list[ProviderEvent]:
    if line.get("parent_tool_use_id") is not None:
        return []
    return [call for block in content_blocks(line) if (call := tool_call(block)) is not None]


def tool_search_call_ids(line: JsonObject) -> set[str]:
    """The ids of one assistant line's ``ToolSearch`` calls (dropped, task 343)."""
    return {
        call_id
        for block in content_blocks(line)
        if block.get("type") == "tool_use"
        and block.get("name") == TOOL_SEARCH_TOOL
        and isinstance(call_id := block.get("id"), str)
        and call_id
    }
