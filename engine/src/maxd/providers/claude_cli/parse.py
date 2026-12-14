"""Pure parts of the claude-subscription provider: command, prompt and stream parsing.

The provider runs the unmodified Claude Code CLI as
``claude -p --output-format stream-json --include-partial-messages``. Each stdout line is one
JSON object; this module maps the lines that matter to the engine's typed stream events:

- ``stream_event`` / ``content_block_delta`` / ``text_delta`` at the top level → ``TextDelta``
- ``rate_limit_event`` whose status is ``rejected`` → ``Error(quota)`` naming the window
- top-level assistant ``tool_use`` blocks → ``ToolCall``; Max's MCP tools lose their
  ``mcp__max__`` prefix, the CLI's own ``WebSearch`` becomes ``web_search``, and its
  ``ToolSearch`` definition lookups are dropped (internal, not an owner-facing step)
- top-level ``tool_result`` blocks → ``ToolResult``, the internal event run execution
  folds into the assistant message's tool digest (task 338); never a run event
- ``result`` → ``Usage`` then ``Done``, or ``Error`` with a code from the API status

Model message starts delimit reply turns; other framing lines do not emit events on their
own. A retried stream is one reply, not two: when the CLI retries after a break, the new
message repeats the fragment (or the whole answer) and ``ReplyStream`` emits only the text
past what already went out. A message that streamed no deltas still yields its whole
assistant text, from its ``assistant`` line or, failing that, from the ``result`` line.
"""

import json
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    ErrorCode,
    ProviderEvent,
    TextDelta,
    ToolCall,
    ToolResult,
    Usage,
)
from maxd.providers.claude_cli.retry import align_leading_whitespace, plan_emission

JsonObject = dict[str, object]

_STATUS_CODES: dict[int, ErrorCode] = {401: "auth", 403: "entitlement", 429: "quota"}


MCP_TOKEN_ENV = "MAX_LOCAL_MCP_TOKEN"
MCP_WAIT_MS = 720_000


#: The one built-in tool Max lets the CLI use on the owner's behalf: its own web
#: search. Physical browsing (opening pages, clicking, signing in) stays on Max's
#: browser tools.
WEB_SEARCH_TOOL = "WebSearch"

#: The CLI's own lookup for deferred MCP tool definitions (task 343). Tool search
#: is on by default in Claude Code, but leaving ``ToolSearch`` out of ``--tools``
#: loads every MCP definition upfront instead, so a run with Max's tools names
#: it explicitly. It is an internal lookup, never an owner-facing step: the
#: parser drops its calls instead of emitting them as run events.
TOOL_SEARCH_TOOL = "ToolSearch"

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
    A run with Max's MCP tools also gets ``ToolSearch`` (see :data:`TOOL_SEARCH_TOOL`)
    so the rarely used definitions stay deferred out of the prompt; a tool-free run
    gets neither it nor any other built-in the caller did not name.
    """
    tools = list(built_in_tools)
    if mcp_url is not None and TOOL_SEARCH_TOOL not in tools:
        tools.append(TOOL_SEARCH_TOOL)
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
        ",".join(tools),
        "--strict-mcp-config",
        "--setting-sources",
        "",
        "--no-session-persistence",
    ]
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


def _object(value: object) -> JsonObject | None:
    if not isinstance(value, dict):
        return None
    items = cast("dict[object, object]", value)
    return {str(key): item for key, item in items.items()}


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _delta_text(line: JsonObject) -> str | None:
    """The text of a top-level text delta, or ``None`` when the line carries none."""
    if line.get("parent_tool_use_id") is not None:
        return None
    event: JsonObject | None = _object(line.get("event"))
    if event is None or event.get("type") != "content_block_delta":
        return None
    delta: JsonObject | None = _object(event.get("delta"))
    if delta is None or delta.get("type") != "text_delta":
        return None
    text: object = delta.get("text")
    return text if isinstance(text, str) and text else None


def _text_delta(line: JsonObject) -> list[ProviderEvent]:
    text = _delta_text(line)
    return [TextDelta(text=text)] if text is not None else []


def _tool_name(raw_name: str) -> str:
    if raw_name in _BUILT_IN_TOOL_NAMES:
        return _BUILT_IN_TOOL_NAMES[raw_name]
    return raw_name.removeprefix("mcp__max__")


def _tool_call(block: JsonObject) -> ToolCall | None:
    """One content block as a ``ToolCall``, or ``None`` when it is not a usable call."""
    if block.get("type") != "tool_use" or block.get("name") == TOOL_SEARCH_TOOL:
        # A ToolSearch call only loads a deferred definition into the model's
        # context; it is not a step the owner sees, and no activity kind names it.
        return None
    call_id = block.get("id")
    raw_name = block.get("name")
    name = _tool_name(raw_name) if isinstance(raw_name, str) else ""
    arguments = _object(block.get("input"))
    if isinstance(call_id, str) and call_id and name:
        return ToolCall(call_id, name, json.dumps(arguments) if arguments is not None else None)
    return None


def _tool_calls(line: JsonObject) -> list[ProviderEvent]:
    if line.get("parent_tool_use_id") is not None:
        return []
    message = _object(line.get("message"))
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return []
    events: list[ProviderEvent] = []
    for value in cast("list[object]", content):
        block = _object(value)
        if block is None:
            continue
        call = _tool_call(block)
        if call is not None:
            events.append(call)
    return events


def _tool_search_call_ids(line: JsonObject) -> set[str]:
    """The ids of one assistant line's ``ToolSearch`` calls (dropped, task 343)."""
    message = _object(line.get("message"))
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return set()
    ids: set[str] = set()
    for value in cast("list[object]", content):
        block = _object(value)
        if (
            block is None
            or block.get("type") != "tool_use"
            or block.get("name") != TOOL_SEARCH_TOOL
        ):
            continue
        call_id = block.get("id")
        if isinstance(call_id, str) and call_id:
            ids.add(call_id)
    return ids


def _result_text(content: object) -> str:
    """A tool result's text: a plain string, or its text blocks joined.

    An image block keeps only a marker; the digest a result feeds is text,
    and the image itself is gone with the run either way.
    """
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for value in cast("list[object]", content):
        block = _object(value)
        if block is None:
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(cast(str, block["text"]))
        elif block.get("type") == "image":
            parts.append("[image]")
    return "\n".join(parts)


def _tool_results(line: JsonObject) -> list[ProviderEvent]:
    """Top-level ``tool_result`` blocks as ``ToolResult`` events (task 338).

    The CLI echoes every tool result back as a ``user`` line, Max's MCP
    tools and its own WebSearch alike; run execution folds them into the
    assistant message's tool digest. A subagent's results
    (``parent_tool_use_id`` set) stay inside that subagent.
    """
    if line.get("parent_tool_use_id") is not None:
        return []
    message = _object(line.get("message"))
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return []
    events: list[ProviderEvent] = []
    for value in cast("list[object]", content):
        block = _object(value)
        if block is None or block.get("type") != "tool_result":
            continue
        call_id = block.get("tool_use_id")
        if isinstance(call_id, str) and call_id:
            events.append(
                ToolResult(
                    call_id, _result_text(block.get("content")), block.get("is_error") is True
                )
            )
    return events


def _rate_limit(line: JsonObject) -> list[ProviderEvent]:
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


def _result(line: JsonObject) -> list[ProviderEvent]:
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


def parse_stream_line(raw: str) -> list[ProviderEvent]:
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


def _line_events(line: JsonObject) -> list[ProviderEvent]:
    match line.get("type"):
        case "stream_event":
            return _text_delta(line)
        case "assistant":
            return _tool_calls(line)
        case "user":
            return _tool_results(line)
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
    """One CLI run's text boundaries; streaming stays incremental within a turn.

    A broken stream is still one reply. When the CLI retries after a break, the new
    message repeats the text already streamed (a fragment, then the full answer, or the
    whole answer twice); a new message that follows no tool call is such a retry, so its
    deltas emit only the text past what already went out and never start a new turn.
    A message whose text departs from what went out (neither is a prefix of the other)
    is no repeat of it, so it starts a new turn with its whole text: the two are never
    spliced into one reply. A message that follows a tool call is a genuine later turn
    and starts one.
    A message that streamed no deltas still yields its whole assistant text, from its
    ``assistant`` line or, failing that, from the ``result`` line.
    """

    def __init__(self) -> None:
        self._message_id: str | None = None
        self._has_message_starts = False
        self._has_text = False
        #: A turn break waiting for the next text: set by a message start or a tool call.
        self._starts_turn = False
        self._tool_call_since_text = False
        #: Text emitted for the current turn group, across retried messages.
        self._emitted_text = ""
        #: Raw deltas of the current message, and how many of them already went out.
        self._buffer = ""
        self._buffer_emitted = 0
        #: The current message's text blocks from its ``assistant`` lines, joined in order.
        self._assistant_id: str | None = None
        self._assistant_text = ""
        #: ToolSearch call ids: their results load a deferred definition, so
        #: like the calls they are internal and never reach the tool digest.
        self._tool_search_ids: set[str] = set()

    def parse(self, raw: str) -> list[ProviderEvent]:
        line = _decode_line(raw)
        if line is None:
            return []
        message = _message_start(line)
        if message is not None:
            self._start_message(message.get("id"))
        if line.get("type") == "assistant" and line.get("parent_tool_use_id") is None:
            self._tool_search_ids.update(_tool_search_call_ids(line))
        return [
            event
            for event in self._events_for_line(line)
            if not (isinstance(event, ToolResult) and event.id in self._tool_search_ids)
        ]

    def _events_for_line(self, line: JsonObject) -> list[ProviderEvent]:
        match line.get("type"):
            case "stream_event":
                text = _delta_text(line)
                if text is None:
                    return []
                self._buffer += text
                events, self._buffer_emitted = self._emit_text(self._buffer, self._buffer_emitted)
                return events
            case "assistant":
                return self._assistant_events(line)
            case "result":
                events = _line_events(line)
                if line.get("is_error") is True:
                    return events
                result = line.get("result")
                if not isinstance(result, str) or not result:
                    return events
                aligned = align_leading_whitespace(self._emitted_text, result)
                text_events, _ = self._emit_text(aligned, 0)
                return [*text_events, *events]
            case _:
                return _line_events(line)

    def _emit_text(self, raw: str, emitted: int) -> tuple[list[ProviderEvent], int]:
        """Emit the part of ``raw`` not already out for this turn group (see ``plan_emission``).

        Returns the events and how many characters of ``raw`` have now been emitted. A text
        that departs from what went out carries its own turn break.
        """
        plan = plan_emission(self._emitted_text, raw, emitted)
        self._emitted_text = plan.emitted_text
        if not plan.text:
            return [], plan.consumed
        return [self._text_event(plan.text, plan.starts_turn)], plan.consumed

    def _text_event(self, text: str, diverges: bool) -> TextDelta:
        starts_turn = diverges or self._starts_turn
        self._starts_turn = False
        self._has_text = True
        return TextDelta("\n\n" + text, starts_turn=True) if starts_turn else TextDelta(text)

    def _tool_call_event(self, call: ToolCall) -> ToolCall:
        # Some CLI streams omit message starts. A top-level tool call then
        # gives us the boundary before the next assistant text.
        self._tool_call_since_text = True
        if not self._has_message_starts and self._has_text:
            self._starts_turn = True
            self._emitted_text = ""
            self._buffer = ""
            self._buffer_emitted = 0
            self._assistant_text = ""
        return call

    def _assistant_events(self, line: JsonObject) -> list[ProviderEvent]:
        if line.get("parent_tool_use_id") is not None:
            return []
        message = _object(line.get("message"))
        content = message.get("content") if message is not None else None
        if not isinstance(content, list):
            return []
        raw_id = message.get("id") if message is not None else None
        message_id = raw_id if isinstance(raw_id, str) and raw_id else None
        if (
            self._message_id is not None
            and message_id is not None
            and message_id != self._message_id
        ):
            # An assistant line for another message: its text belongs to that turn,
            # not this one. Its tool calls are still exposed, as before.
            return [
                self._tool_call_event(event) if isinstance(event, ToolCall) else event
                for event in _tool_calls(line)
            ]
        if message_id is None or message_id != self._assistant_id:
            # A message's text blocks, one line or one per block, are one text, as its
            # deltas are; a line naming no message stands on its own.
            self._assistant_text = ""
        self._assistant_id = message_id
        events: list[ProviderEvent] = []
        for value in cast("list[object]", content):
            block = _object(value)
            if block is None:
                continue
            if block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str) and text:
                    self._assistant_text += text
                    text_events, _ = self._emit_text(self._assistant_text, 0)
                    events.extend(text_events)
            else:
                call = _tool_call(block)
                if call is not None:
                    events.append(self._tool_call_event(call))
        return events

    def _start_message(self, message_id: object) -> None:
        if isinstance(message_id, str) and message_id and message_id == self._message_id:
            return
        is_retry = self._has_text and not self._tool_call_since_text
        self._message_id = message_id if isinstance(message_id, str) else None
        self._has_message_starts = True
        self._tool_call_since_text = False
        self._buffer = ""
        self._buffer_emitted = 0
        self._assistant_id = None
        self._assistant_text = ""
        if is_retry:
            self._starts_turn = False
        else:
            self._emitted_text = ""
            self._starts_turn = self._has_text
