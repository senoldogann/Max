"""Stateless readers for single claude stream lines: tool results, rate limits, the result.

Moved out of ``parse`` (task 547) so the stream parser stays under the 400-line rule
when it learned to follow sub-agents; behaviour is unchanged. ``usage_tokens`` is the
one reading of a usage object both the result line and a sub-agent's messages share.
"""

from datetime import UTC, datetime
from typing import cast

from maxd.providers.base import Done, Error, ErrorCode, ProviderEvent, ToolResult, Usage

JsonObject = dict[str, object]

_STATUS_CODES: dict[int, ErrorCode] = {401: "auth", 403: "entitlement", 429: "quota"}


def json_object(value: object) -> JsonObject | None:
    """``value`` as a JSON object with string keys, or ``None`` when it is not one."""
    if not isinstance(value, dict):
        return None
    items = cast("dict[object, object]", value)
    return {str(key): item for key, item in items.items()}


def json_int(value: object) -> int:
    """An integer field, or 0 for anything else (a bool included)."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def content_blocks(line: JsonObject) -> list[JsonObject]:
    """The object blocks of a line's ``message.content``; none when it has no list."""
    message = json_object(line.get("message"))
    content = message.get("content") if message is not None else None
    if not isinstance(content, list):
        return []
    blocks: list[JsonObject] = []
    for value in cast("list[object]", content):
        block = json_object(value)
        if block is not None:
            blocks.append(block)
    return blocks


def usage_tokens(usage: JsonObject) -> tuple[int, int]:
    """Input (fresh plus cache written and read) and output tokens of one usage object."""
    input_tokens = (
        json_int(usage.get("input_tokens"))
        + json_int(usage.get("cache_creation_input_tokens"))
        + json_int(usage.get("cache_read_input_tokens"))
    )
    return input_tokens, json_int(usage.get("output_tokens"))


def usage_breakdown(usage: JsonObject) -> tuple[int, int, int, int]:
    """Fresh input, cache creation, cache read and output tokens, kept apart."""
    return (
        json_int(usage.get("input_tokens")),
        json_int(usage.get("cache_creation_input_tokens")),
        json_int(usage.get("cache_read_input_tokens")),
        json_int(usage.get("output_tokens")),
    )


def model_usage_tokens(line: JsonObject) -> tuple[int, int] | None:
    """The run's tokens from a ``result`` line's ``modelUsage``, every model summed, or
    ``None`` when the line has none. The CLI counts it from each message's final usage,
    so it is exact where the ``assistant`` lines' snapshots undercount output (found in
    review 529 r1)."""
    models = json_object(line.get("modelUsage"))
    # An empty dict is as good as none: returning (0, 0) would make a run with
    # sub-agents report zero usage instead of its stream totals (review 529 r2).
    if not models:
        return None
    input_tokens = output_tokens = 0
    for value in models.values():
        model = json_object(value) or {}
        input_tokens += (
            json_int(model.get("inputTokens"))
            + json_int(model.get("cacheReadInputTokens"))
            + json_int(model.get("cacheCreationInputTokens"))
        )
        output_tokens += json_int(model.get("outputTokens"))
    return input_tokens, output_tokens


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
        block = json_object(value)
        if block is None:
            continue
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(cast(str, block["text"]))
        elif block.get("type") == "image":
            parts.append("[image]")
    return "\n".join(parts)


def tool_results(line: JsonObject) -> list[ProviderEvent]:
    """Top-level ``tool_result`` blocks as ``ToolResult`` events (task 338).

    The CLI echoes every tool result back as a ``user`` line, Max's MCP
    tools and its sub-agent hand-backs alike; run execution folds them into the
    assistant message's tool digest. A subagent's results
    (``parent_tool_use_id`` set) stay inside that subagent.
    """
    if line.get("parent_tool_use_id") is not None:
        return []
    events: list[ProviderEvent] = []
    for block in content_blocks(line):
        if block.get("type") != "tool_result":
            continue
        call_id = block.get("tool_use_id")
        if isinstance(call_id, str) and call_id:
            events.append(
                ToolResult(
                    call_id, _result_text(block.get("content")), block.get("is_error") is True
                )
            )
    return events


def rate_limit(line: JsonObject) -> list[ProviderEvent]:
    """A rejected ``rate_limit_event`` as a ``quota`` error naming its window."""
    info: JsonObject | None = json_object(line.get("rate_limit_info"))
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
    code: int = json_int(status)
    if code in _STATUS_CODES:
        return _STATUS_CODES[code]
    return "transient" if code >= 500 else "unavailable"


def result_events(line: JsonObject) -> list[ProviderEvent]:
    """The ``result`` line: ``Usage`` then ``Done``, or an ``Error`` from the API status."""
    if line.get("is_error") is True:
        message: object = line.get("result")
        return [
            Error(
                code=_error_code(line.get("api_error_status")),
                message=message if isinstance(message, str) and message else "claude failed",
            )
        ]
    fresh, cache_creation, cache_read, output_tokens = usage_breakdown(
        json_object(line.get("usage")) or {}
    )
    turns = line.get("num_turns")
    num_turns = turns if isinstance(turns, int) and not isinstance(turns, bool) else None
    return [
        Usage(
            input_tokens=fresh + cache_creation + cache_read,
            output_tokens=output_tokens,
            fresh_input_tokens=fresh,
            cache_read_tokens=cache_read,
            cache_creation_tokens=cache_creation,
            num_turns=num_turns,
        ),
        Done(),
    ]
