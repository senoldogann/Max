"""Pure parts of the claude-subscription provider: command, prompt and stream parsing.

The provider runs the unmodified Claude Code CLI as
``claude -p --output-format stream-json --include-partial-messages``. Each stdout line is one
JSON object; this module maps the lines that matter to the engine's typed stream events:

- ``stream_event`` / ``content_block_delta`` / ``text_delta`` at the top level → ``TextDelta``
- ``rate_limit_event`` whose status is ``rejected`` → ``Error(quota)`` naming the window
- ``result`` → ``Usage`` then ``Done``, or ``Error`` with a code from the API status

Every other line (init, status, partial message starts and stops, whole assistant messages)
carries nothing the run needs and maps to no event.
"""

import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.providers.base import ChatMessage, Done, Error, ErrorCode, StreamEvent, TextDelta, Usage

JsonObject = dict[str, object]

_STATUS_CODES: dict[int, ErrorCode] = {401: "auth", 403: "entitlement", 429: "quota"}


def build_command(executable: Path, system_prompt: str) -> list[str]:
    """The CLI invocation: print mode, streamed JSON with partial messages, Max's own system
    prompt, no built-in tools, no MCP servers or settings from the owner's Claude Code setup,
    and no saved session. The prompt itself goes to stdin."""
    return [
        str(executable),
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
        "--system-prompt",
        system_prompt,
        "--tools",
        "",
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--no-session-persistence",
    ]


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


def _rate_limit(line: JsonObject) -> list[StreamEvent]:
    info: JsonObject | None = _object(line.get("rate_limit_info"))
    if info is None or info.get("status") != "rejected":
        return []
    window: object = info.get("rateLimitType")
    resets: object = info.get("resetsAt")
    when: str = (
        datetime.fromtimestamp(resets, UTC).isoformat()
        if isinstance(resets, int) and not isinstance(resets, bool)
        else "an unknown time"
    )
    name: str = window.replace("_", "-") if isinstance(window, str) else "usage"
    return [Error(code="quota", message=f"the Claude {name} limit is used up; it resets at {when}")]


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
    stripped: str = raw.strip()
    if not stripped:
        return []
    line: JsonObject | None = _object(json.loads(stripped))
    if line is None:
        raise ValueError(f"claude stream line is not a JSON object: {stripped[:200]}")
    match line.get("type"):
        case "stream_event":
            return _text_delta(line)
        case "rate_limit_event":
            return _rate_limit(line)
        case "result":
            return _result(line)
        case _:
            return []
