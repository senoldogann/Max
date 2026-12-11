"""Pure parts of the claude-subscription provider: command, prompt and stream parsing.

The provider runs the unmodified Claude Code CLI as
``claude -p --output-format stream-json --include-partial-messages``. Each stdout line is one
JSON object; this module maps the lines that matter to the engine's typed stream events:

- ``stream_event`` / ``content_block_delta`` / ``text_delta`` at the top level → ``TextDelta``
- ``rate_limit_event`` whose status is ``rejected`` → ``Error(quota)`` naming the window
- top-level assistant ``tool_use`` blocks → ``ToolCall``; Max's MCP tools lose their
  ``mcp__max__`` prefix and the CLI's own ``WebSearch`` becomes ``web_search``
- ``result`` → ``Usage`` then ``Done``, or ``Error`` with a code from the API status

Model message starts delimit reply turns; other framing lines and whole
assistant text do not emit events.
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    ErrorCode,
    StreamEvent,
    TextDelta,
    ToolCall,
    Usage,
)

JsonObject = dict[str, object]

_STATUS_CODES: dict[int, ErrorCode] = {401: "auth", 403: "entitlement", 429: "quota"}


MCP_TOKEN_ENV = "MAX_LOCAL_MCP_TOKEN"
MCP_WAIT_MS = 720_000


#: The one built-in tool Max lets the CLI use: its own web search. Physical browsing
#: (opening pages, clicking, signing in) stays on Max's browser tools.
WEB_SEARCH_TOOL = "WebSearch"

#: The CLI's built-in tool names as Max's run events and apps name them.
_BUILT_IN_TOOL_NAMES: dict[str, str] = {WEB_SEARCH_TOOL: "web_search"}


def build_command(
    executable: Path,
    system_prompt_file: Path,
    mcp_url: str | None,
    built_in_tools: Sequence[str],
) -> list[str]:
    """The CLI invocation: print mode, streamed JSON with partial messages, Max's own system
    prompt from a private file (never argv, where any local process could read
    SOUL and MEMORY), only the named built-in tools, no settings from the owner's
    Claude Code setup, and no saved session. The prompt itself goes to stdin.

    Print mode denies any tool that is not allowed, so each built-in tool is both made
    available (``--tools``) and allowed (``--allowedTools``), like Max's MCP tools.
    """
    command = [
        str(executable),
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--system-prompt-file",
        str(system_prompt_file),
        "--tools",
        ",".join(built_in_tools),
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--no-session-persistence",
    ]
    allowed: list[str] = list(built_in_tools)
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


def _object(value: object) -> JsonObject | None:
    if not isinstance(value, dict):
        return None
    items = cast("dict[object, object]", value)
    return {str(key): item for key, item in items.items()}


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _text_delta(line: JsonObject) -> list[StreamEvent]:
    if line.get("parent_tool_use_id") is not None:
        return []
    event: JsonObject | None = _object(line.get("event"))
    if event is None or event.get("type") != "content_block_delta":
        return []
    delta: JsonObject | None = _object(event.get("delta"))
    if delta is None or delta.get("type") != "text_delta":
        return []
    text: object = delta.get("text")
    return [TextDelta(text=text)] if isinstance(text, str) and text else []


def _tool_name(raw_name: str) -> str:
    if raw_name in _BUILT_IN_TOOL_NAMES:
        return _BUILT_IN_TOOL_NAMES[raw_name]
    return raw_name.removeprefix("mcp__max__")


def _tool_calls(line: JsonObject) -> list[StreamEvent]:
    if line.get("parent_tool_use_id") is not None:
        return []
    message = _object(line.get("message"))
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return []
    events: list[StreamEvent] = []
    for value in cast("list[object]", content):
        block = _object(value)
        if block is None or block.get("type") != "tool_use":
            continue
        call_id = block.get("id")
        raw_name = block.get("name")
        name = _tool_name(raw_name) if isinstance(raw_name, str) else ""
        arguments = _object(block.get("input"))
        if isinstance(call_id, str) and call_id and name:
            events.append(
                ToolCall(call_id, name, json.dumps(arguments) if arguments is not None else None)
            )
    return events


def _rate_limit(line: JsonObject) -> list[StreamEvent]:
    info: JsonObject | None = _object(line.get("rate_limit_info"))
    if info is None or info.get("status") != "rejected":
        return []
    window: object = info.get("rateLimitType")
    resets: object = info.get("resetsAt")
    epoch: int | None = None
    if isinstance(resets, int) and not isinstance(resets, bool):
        epoch = resets
    when: str = (
        datetime.fromtimestamp(epoch, UTC).isoformat() if epoch is not None else "an unknown time"
    )
    name: str = window.replace("_", "-") if isinstance(window, str) else "usage"
    return [
        Error(
            code="quota",
            message=f"the Claude {name} limit is used up; it resets at {when}",
            resets_at=epoch,
        )
    ]


def _error_code(status: object) -> ErrorCode:
    code: int = _int(status)
    if code in _STATUS_CODES:
        return _STATUS_CODES[code]
    return "transient" if code >= 500 else "unavailable"


def _result(line: JsonObject) -> list[StreamEvent]:
    if line.get("is_error") is True:
        message: object = line.get("result")
        return [
            Error(
                code=_error_code(line.get("api_error_status")),
                message=message if isinstance(message, str) and message else "claude failed",
            )
        ]
    usage: JsonObject = _object(line.get("usage")) or {}
    input_tokens: int = (
        _int(usage.get("input_tokens"))
        + _int(usage.get("cache_creation_input_tokens"))
        + _int(usage.get("cache_read_input_tokens"))
    )
    return [
        Usage(input_tokens=input_tokens, output_tokens=_int(usage.get("output_tokens"))),
        Done(),
    ]


def parse_stream_line(raw: str) -> list[StreamEvent]:
    """The events one stdout line carries, in order; most lines carry none.

    Raises ``ValueError`` when the line is not a JSON object, which means the CLI's output
    format changed and the run cannot be trusted.
    """
    line = _decode_line(raw)
    return _line_events(line) if line is not None else []


def _decode_line(raw: str) -> JsonObject | None:
    stripped: str = raw.strip()
    if not stripped:
        return None
    line: JsonObject | None = _object(json.loads(stripped))
    if line is None:
        raise ValueError(f"claude stream line is not a JSON object: {stripped[:200]}")
    return line


def _line_events(line: JsonObject) -> list[StreamEvent]:
    match line.get("type"):
        case "stream_event":
            return _text_delta(line)
        case "assistant":
            return _tool_calls(line)
        case "rate_limit_event":
            return _rate_limit(line)
        case "result":
            return _result(line)
        case _:
            return []


def _message_start(line: JsonObject) -> JsonObject | None:
    if line.get("type") != "stream_event" or line.get("parent_tool_use_id") is not None:
        return None
    event = _object(line.get("event"))
    if event is None or event.get("type") != "message_start":
        return None
    return _object(event.get("message"))


class ReplyStream:
    """One CLI run's text boundaries; streaming stays incremental within a turn."""

    def __init__(self) -> None:
        self._message_id: str | None = None
        self._has_message_starts = False
        self._has_text = False
        self._starts_turn = False

    def parse(self, raw: str) -> list[StreamEvent]:
        line = _decode_line(raw)
        if line is None:
            return []
        message = _message_start(line)
        if message is not None:
            self._start_message(message.get("id"))
        return [self._with_boundary(event) for event in _line_events(line)]

    def _start_message(self, message_id: object) -> None:
        if isinstance(message_id, str) and message_id and message_id == self._message_id:
            return
        self._message_id = message_id if isinstance(message_id, str) else None
        self._has_message_starts = True
        self._starts_turn = self._has_text

    def _with_boundary(self, event: StreamEvent) -> StreamEvent:
        # Some CLI streams omit message starts. A top-level tool call then
        # gives us the boundary before the next assistant text.
        if isinstance(event, ToolCall) and not self._has_message_starts:
            self._starts_turn = self._has_text
        if not isinstance(event, TextDelta):
            return event
        self._has_text = True
        if not self._starts_turn:
            return event
        self._starts_turn = False
        return TextDelta("\n\n" + event.text, starts_turn=True)
