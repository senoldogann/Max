"""Private decoder for OpenCode Go's Chat Completions stream."""

import json
from dataclasses import dataclass, field
from typing import cast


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
    size: int = 0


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


def _decode(raw: str) -> dict[str, object]:
    try:
        return _object(json.loads(raw, parse_constant=_reject_json_constant))
    except (ValueError, RecursionError):
        raise InvalidGoStream("Invalid JSON in the provider stream") from None


def _identity(before: str, value: object) -> str:
    if value is None:
        return before
    after = _string(value)
    if before and after != before:
        raise InvalidGoStream("Tool identity changed mid-stream")
    return after


class GoStream:
    """Feed stripped SSE lines; do not emit tool calls before the final sentinel."""

    def __init__(self) -> None:
        self.done = False
        self._data: list[str] = []
        self._data_size = 0
        self._calls: dict[int, _Fragments] = {}
        self._reason: str | None = None
        self._usage: dict[str, object] | None = None

    def feed(self, line: str) -> tuple[GoEvent, ...]:
        if self.done:
            return ()
        if line.startswith("data:"):
            value = line[5:].removeprefix(" ")
            self._data_size += len(value) + 1
            if self._data_size > 1_048_576:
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
        if choice.get("index", 0) != 0:
            raise InvalidGoStream("Unexpected completion choice index")
        delta = _object(choice.get("delta", {}))
        for tool in _array(delta.get("tool_calls", [])):
            self._tool_delta(_object(tool))
        if (reason := choice.get("finish_reason")) is not None:
            self._reason = _string(reason)
        value = delta.get("content")
        return (GoText(_string(value)),) if value is not None and value != "" else ()

    def _tool_delta(self, tool: dict[str, object]) -> None:
        index = tool.get("index")
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < 128:
            raise InvalidGoStream("Invalid tool index")
        call = self._calls.setdefault(index, _Fragments())
        call.id = _identity(call.id, tool.get("id"))
        function = _object(tool.get("function", {}))
        call.name = _identity(call.name, function.get("name"))
        if (arguments := function.get("arguments")) is not None:
            part = _string(arguments)
            call.size += len(part)
            if call.size > 1_048_576:
                raise InvalidGoStream("Tool arguments are too large")
            if part:
                call.parts.append(part)

    def _finish(self) -> tuple[GoEvent, ...]:
        if not self._reason:
            raise InvalidGoStream("Provider omitted the finish reason")
        tools: list[GoEvent] = []
        seen: set[str] = set()
        if self._reason == "tool_calls" and not self._calls:
            raise InvalidGoStream("Provider finished without a tool call")
        if self._reason == "tool_calls":
            for _, call in sorted(self._calls.items()):
                if not call.id or not call.name or call.id in seen:
                    raise InvalidGoStream("Invalid or duplicate tool identity")
                seen.add(call.id)
                tools.append(GoTool(call.id, call.name, _decode("".join(call.parts))))
        self.done = True
        return (*tools, GoDone(self._reason, self._usage))
