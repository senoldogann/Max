"""Pure parts of the claude-subscription provider: command, prompt and stream parsing.

The provider runs the unmodified Claude Code CLI as
``claude -p --output-format stream-json --include-partial-messages``. Each stdout line is one
JSON object; this module maps the lines that matter to the engine's typed stream events:

- ``stream_event`` / ``content_block_delta`` / ``text_delta`` at the top level → ``TextDelta``
- ``rate_limit_event`` whose status is ``rejected`` → ``Error(quota)`` naming the window
- top-level assistant ``tool_use`` blocks → ``ToolCall``; Max's MCP tools lose their
  ``mcp__max__`` prefix (web search is Max's own ``web_search`` since task 351; the
  CLI's search is never offered), and its ``ToolSearch`` definition lookups are
  dropped (internal, not an owner-facing step)
- top-level ``tool_result`` blocks → ``ToolResult``, the internal event run execution
  folds into the assistant message's tool digest (task 338); never a run event
- ``result`` → ``Usage`` then ``Done``, or ``Error`` with a code from the API status
- lines with a ``parent_tool_use_id`` come from a sub-agent the CLI's ``Agent`` tool
  started (task 547): their tool calls carry its index and depth (see ``agents``), its
  usage is reported when it hands back and counted in the run's, and its text is dropped

Model message starts delimit reply turns; other framing lines do not emit events on their
own. A retried stream is one reply, not two: when the CLI retries after a break, the new
message repeats the fragment (or the whole answer) and ``ReplyStream`` emits only the text
past what already went out. A message that streamed no deltas still yields its whole
assistant text, from its ``assistant`` line or, failing that, from the ``result`` line.

The command, the prompt and the version check live in ``command`` and are re-exported here;
the names both halves share live in ``names`` (task 549 split the file under the 400-line
rule without changing a caller).
"""

import json
from typing import cast

from maxd.providers.base import ProviderEvent, TextDelta, ToolCall, ToolResult, Usage
from maxd.providers.claude_cli.agents import (
    MAIN_AGENT,
    SUBAGENT_TOOL_NAME,
    SUBAGENT_TOOLS,
    AgentRef,
    AgentTracker,
    agent_type,
)
from maxd.providers.claude_cli.command import (
    MINIMUM_CLAUDE_VERSION,
    build_command,
    build_prompt,
    format_cli_version,
    parse_cli_version,
)
from maxd.providers.claude_cli.lines import (
    JsonObject,
    content_blocks,
    json_object,
    model_usage_tokens,
    rate_limit,
    result_events,
    tool_results,
)
from maxd.providers.claude_cli.names import (
    MCP_TOKEN_ENV,
    MCP_WAIT_MS,
    SUBAGENT_TOOL,
    TOOL_SEARCH_TOOL,
)
from maxd.providers.claude_cli.recovery_steps import RecoverySteps
from maxd.providers.claude_cli.retry import align_leading_whitespace, plan_emission

__all__ = [
    "MCP_TOKEN_ENV",
    "MCP_WAIT_MS",
    "MINIMUM_CLAUDE_VERSION",
    "SUBAGENT_TOOL",
    "TOOL_SEARCH_TOOL",
    "ReplyStream",
    "build_command",
    "build_prompt",
    "format_cli_version",
    "parse_cli_version",
    "parse_stream_line",
]

#: The CLI's built-in tool names as Max's run events and apps name them: only its
#: sub-agent start, since web search is Max's own MCP tool (task 351).
_BUILT_IN_TOOL_NAMES: dict[str, str] = dict.fromkeys(SUBAGENT_TOOLS, SUBAGENT_TOOL_NAME)
_MCP_PREFIX = "mcp__max__"


def _delta_text(line: JsonObject) -> str | None:
    """The text of a top-level text delta, or ``None`` when the line carries none."""
    if line.get("parent_tool_use_id") is not None:
        return None
    event: JsonObject | None = json_object(line.get("event"))
    if event is None or event.get("type") != "content_block_delta":
        return None
    delta: JsonObject | None = json_object(event.get("delta"))
    if delta is None or delta.get("type") != "text_delta":
        return None
    text: object = delta.get("text")
    return text if isinstance(text, str) and text else None


def _text_delta(line: JsonObject) -> list[ProviderEvent]:
    text = _delta_text(line)
    return [TextDelta(text=text)] if text is not None else []


def _tool_name(raw_name: object) -> str:
    """Max's name for a CLI tool, or ``""`` for one Max never offered: only Max's MCP tools
    and the built-ins in ``_BUILT_IN_TOOL_NAMES`` are steps. Any other
    name (``ToolSearch``, or a ``Bash`` a sub-agent's prompt made it try, which the CLI
    refuses) is dropped: no activity kind names it (found in review 529 r1).
    """
    if not isinstance(raw_name, str):
        return ""
    if raw_name in _BUILT_IN_TOOL_NAMES:
        return _BUILT_IN_TOOL_NAMES[raw_name]
    return raw_name.removeprefix(_MCP_PREFIX) if raw_name.startswith(_MCP_PREFIX) else ""


def _tool_call(
    block: JsonObject, agent: AgentRef = MAIN_AGENT, kind: str | None = None
) -> ToolCall | None:
    """One content block as ``agent``'s ``ToolCall``, or ``None`` when it is not a usable call."""
    if block.get("type") != "tool_use":
        return None
    call_id = block.get("id")
    name = _tool_name(block.get("name"))
    # MCP receives proposal fields separately; never copy them to run events.
    arguments = None if name == "skill_propose" else json_object(block.get("input"))
    if isinstance(call_id, str) and call_id and name:
        arguments_json = json.dumps(arguments) if arguments is not None else None
        return ToolCall(call_id, name, arguments_json, agent.index, agent.depth, kind)
    return None


def _started_type(call: ToolCall) -> str | None:
    """The ``subagent_type`` an ``Agent`` call asks for, as Max records it."""
    if call.name != SUBAGENT_TOOL_NAME or call.arguments_json is None:
        return None
    try:
        arguments = json_object(json.loads(call.arguments_json))
    except ValueError:
        return None
    return agent_type(arguments.get("subagent_type")) if arguments is not None else None


def _tool_calls(line: JsonObject) -> list[ProviderEvent]:
    if line.get("parent_tool_use_id") is not None:
        return []
    return [call for block in content_blocks(line) if (call := _tool_call(block)) is not None]


def _tool_search_call_ids(line: JsonObject) -> set[str]:
    """The ids of one assistant line's ``ToolSearch`` calls (dropped, task 343)."""
    return {
        call_id
        for block in content_blocks(line)
        if block.get("type") == "tool_use"
        and block.get("name") == TOOL_SEARCH_TOOL
        and isinstance(call_id := block.get("id"), str)
        and call_id
    }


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
    line: JsonObject | None = json_object(json.loads(stripped))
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
            return tool_results(line)
        case "rate_limit_event":
            return rate_limit(line)
        case "result":
            return result_events(line)
        case _:
            return []


def _message_start(line: JsonObject) -> JsonObject | None:
    if line.get("type") != "stream_event" or line.get("parent_tool_use_id") is not None:
        return None
    event = json_object(line.get("event"))
    if event is None or event.get("type") != "message_start":
        return None
    return json_object(event.get("message"))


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

    Sub-agents (task 547): a line that names a ``parent_tool_use_id`` belongs to a
    sub-agent. Its tool calls come out with the sub-agent's index and depth, each one
    reports its usage when it hands back, and the run's usage counts every agent. Its
    text never reaches the reply and its lines never move the reply's turn boundaries.
    """

    def __init__(self) -> None:
        self._agents = AgentTracker()
        self._steps = RecoverySteps()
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
            case "user":
                # Both readings of a tool-result envelope: the internal
                # ToolResult for the digest (task 338) and the redacted
                # recovery step the apps may see (task 577), then what a
                # sub-agent that handed back here used (task 547).
                return [
                    *tool_results(line),
                    *self._steps.results(line),
                    *self._agents.finish(line),
                ]
            case "result":
                reported = model_usage_tokens(line)
                events = [
                    self._agents.with_subagents(event, reported)
                    if isinstance(event, Usage)
                    else event
                    for event in _line_events(line)
                ]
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
        if call.name == SUBAGENT_TOOL_NAME:
            self._agents.start(call.id, MAIN_AGENT, _started_type(call))
        self._steps.observe(call)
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

    def _subagent_events(self, line: JsonObject) -> list[ProviderEvent]:
        """A sub-agent's ``assistant`` line: its tool calls only, never its text."""
        agent = self._agents.source(line)
        self._agents.note_message(agent, line)
        events: list[ProviderEvent] = []
        for block in content_blocks(line):
            call = _tool_call(block, agent, self._agents.type_of(agent.index))
            # A worker is never offered ``Agent``: the CLI refuses its start, so it opens
            # no sub-agent the feed would count (review 529 r3, N4).
            if call is None or call.name == SUBAGENT_TOOL_NAME:
                continue
            events.append(call)
        return events

    def _assistant_events(self, line: JsonObject) -> list[ProviderEvent]:
        if line.get("parent_tool_use_id") is not None:
            return self._subagent_events(line)
        message = json_object(line.get("message"))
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
            block = json_object(value)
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
