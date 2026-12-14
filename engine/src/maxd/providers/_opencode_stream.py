"""Private decoder for OpenCode Go's Chat Completions stream."""

import json
from dataclasses import dataclass, field
from math import isfinite
from typing import cast

MAX_TOOL_CALLS = 8
MAX_ARGUMENT_BYTES = 256 * 1024
MAX_EVENT_BYTES = 1024 * 1024


class InvalidGoStream(ValueError):
    """The provider sent an incomplete or invalid turn."""


@dataclass(frozen=True)
class GoText:
    text: str


@dataclass(frozen=True)
class GoTool:
    id: str
    name: str
    arguments: dict[str, object]


@dataclass(frozen=True)
class GoDone:
    finish_reason: str
    usage: dict[str, object] | None


type GoEvent = GoText | GoTool | GoDone


@dataclass
class _Fragments:
    id: str = ""
    name: str = ""
    parts: list[str] = field(default_factory=list)


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise InvalidGoStream("Expected an object in the provider stream")
    return cast(dict[str, object], value)


def _array(value: object) -> list[object]:
    if not isinstance(value, list):
        raise InvalidGoStream("Expected an array in the provider stream")
    return cast(list[object], value)


def _string(value: object) -> str:
    if not isinstance(value, str):
        raise InvalidGoStream("Expected text in the provider stream")
    return value


def _reject_json_constant(_token: str) -> None:
    raise ValueError("Non-finite JSON value")


def _finite_float(value: str) -> float:
    parsed = float(value)
    if not isfinite(parsed):
        raise ValueError("Non-finite JSON value")
    return parsed


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _byte_size(value: str) -> int:
    try:
        return len(value.encode("utf-8"))
    except UnicodeError:
        raise InvalidGoStream("Provider stream contains invalid Unicode") from None


def _decode(raw: str) -> dict[str, object]:
    try:
        return _object(
            json.loads(
                raw,
                parse_constant=_reject_json_constant,
                parse_float=_finite_float,
                object_pairs_hook=_unique_pairs,
            )
        )
    except (ValueError, RecursionError):
        raise InvalidGoStream("Invalid JSON in the provider stream") from None


def _identity(before: str, value: object) -> str:
    if value is None:
        return before
    after = _string(value)
    if not after or _byte_size(after) > 256 or (before and after != before):
        raise InvalidGoStream("Tool identity changed mid-stream")
    return after


class GoStream:
    """Feed stripped SSE lines; do not emit tool calls before the final sentinel."""

    def __init__(self) -> None:
        self.done = False
        self._data: list[str] = []
        self._data_size = 0
        self._argument_bytes = 0
        self._calls: dict[int, _Fragments] = {}
        self._reason: str | None = None
        self._usage: dict[str, object] | None = None

    def feed(self, line: str) -> tuple[GoEvent, ...]:
        if self.done:
            return ()
        if line.startswith("data:"):
            value = line[5:].removeprefix(" ")
            self._data_size += _byte_size(value) + 1
            if self._data_size > MAX_EVENT_BYTES:
                raise InvalidGoStream("Provider event is too large")
            self._data.append(value)
        if line or not self._data:
            return ()
        raw = "\n".join(self._data)
        self._data.clear()
        self._data_size = 0
        if raw == "[DONE]":
            return self._finish()
        return self._chunk(_decode(raw))

    def end(self) -> None:
        if not self.done:
            raise InvalidGoStream("Provider stream ended without a final event")

    def _chunk(self, chunk: dict[str, object]) -> tuple[GoEvent, ...]:
        if chunk.get("error") is not None:
            raise InvalidGoStream("Provider sent an error in the stream")
        if (usage := chunk.get("usage")) is not None:
            self._usage = _object(usage)
        choices = _array(chunk.get("choices", []))
        if not choices:
            return ()
        if len(choices) != 1 or self._reason is not None:
            raise InvalidGoStream("Unexpected completion choice in the provider stream")
        choice = _object(choices[0])
        index = choice.get("index", 0)
        if type(index) is not int or index != 0:
            raise InvalidGoStream("Unexpected completion choice index")
        delta = _object(choice.get("delta", {}))
        if delta.get("function_call") is not None:
            raise InvalidGoStream("Unsupported function call in the provider stream")
        for tool in _array(delta.get("tool_calls", [])):
            self._tool_delta(_object(tool))
        if (reason := choice.get("finish_reason")) is not None:
            self._reason = _string(reason)
        value = delta.get("content")
        return (GoText(_string(value)),) if value is not None and value != "" else ()

    def _tool_delta(self, tool: dict[str, object]) -> None:
        index = tool.get("index")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < MAX_TOOL_CALLS:
            raise InvalidGoStream("Invalid tool index")
        kind = tool.get("type")
        if kind is not None and kind != "function":
            raise InvalidGoStream("Unsupported tool call type")
        call = self._calls.setdefault(index, _Fragments())
        call.id = _identity(call.id, tool.get("id"))
        function = _object(tool.get("function", {}))
        call.name = _identity(call.name, function.get("name"))
        if (arguments := function.get("arguments")) is not None:
            part = _string(arguments)
            self._argument_bytes += _byte_size(part)
            if self._argument_bytes > MAX_ARGUMENT_BYTES:
                raise InvalidGoStream("Tool arguments are too large")
            if part:
                call.parts.append(part)

    def _finish(self) -> tuple[GoEvent, ...]:
        if not self._reason:
            raise InvalidGoStream("Provider omitted the finish reason")
        tools: list[GoEvent] = []
        seen: set[str] = set()
        if (self._reason == "tool_calls") != bool(self._calls):
            raise InvalidGoStream("Tool calls disagree with the provider finish reason")
        if set(self._calls) != set(range(len(self._calls))):
            raise InvalidGoStream("Provider skipped a tool index")
        if self._reason == "tool_calls":
            for _, call in sorted(self._calls.items()):
                if not call.id or not call.name or call.id in seen:
                    raise InvalidGoStream("Invalid or duplicate tool identity")
                seen.add(call.id)
                tools.append(GoTool(call.id, call.name, _decode("".join(call.parts))))
        self.done = True
        return (*tools, GoDone(self._reason, self._usage))
