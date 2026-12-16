"""Deterministic scripted provider for end-to-end tests (task 91).

Selected only with ``MAX_PROVIDER=scripted`` and ``MAX_TEST_MODE=1``; the
settings layer refuses it otherwise, so a production install can never replay
a script. The script is a JSON file: ``{"turns": [[step, ...], ...]}`` where
each provider call replays the next turn. A step is one of:

- ``{"type": "text", "text": "..."}`` — one streamed text delta.
- ``{"type": "tool_call", "id": "...", "name": "...", "arguments": {...}}``
- ``{"type": "tool_result", "id": "...", "text": "...", "is_error": false}`` — the
  result answering the ``tool_call`` with that id, as the CLI echoes it back.
- ``{"type": "usage", "input_tokens": 1, "output_tokens": 2}``
- ``{"type": "wait", "milliseconds": 500}`` — pause, so a test can stop the run.
- ``{"type": "approval", "label": "Send reply", "allowed_text": "...",
  "denied_text": "..."}`` — ask through the real approval gate, then stream
  the text matching the owner's answer. Without a run token this is a
  ``malformed`` error, never a silent denial.
- ``{"type": "error", "code": "transient", "message": "..."}``

Every turn ends with ``Done`` unless it ends with an error step. Running past
the last turn is an error, never a silent repeat: a test that drives more
runs than it scripted must fail loudly.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from maxd.agent.run_tokens import RunTokens
from maxd.agent.tools.approval_gate import ApprovalGate
from maxd.agent.tools.gate import ToolTarget
from maxd.json_types import JsonObject, JsonValue
from maxd.memory.diff import LineChange
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ERROR_CODES,
    ChatMessage,
    Done,
    Error,
    ErrorCode,
    McpConnection,
    ProviderEvent,
    StreamEvent,
    TextDelta,
    ToolCall,
    ToolResult,
    Usage,
)


class ScriptError(ValueError):
    """The scripted-provider file is missing or malformed."""


@dataclass(frozen=True, slots=True)
class _ApprovalStep:
    label: str
    allowed_text: str
    denied_text: str
    #: When set, the step asks as a SOUL.md write adding this text
    #: instead of a browser click, so the card carries a full-text row
    #: (task 361). A SOUL.md write always asks, whatever the policy.
    memory_text: str | None = None


type _Step = ProviderEvent | _ApprovalStep | int  # int: wait this many milliseconds


def _string(step: JsonObject, key: str) -> str:
    value = step.get(key)
    if not isinstance(value, str) or not value:
        raise ScriptError(f"script step field {key!r} must be a non-empty string")
    return value


def _tokens(step: JsonObject, key: str) -> int | None:
    value = step.get(key)
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    raise ScriptError(f"script step field {key!r} must be an integer or null")


def _parse_step(raw: JsonValue) -> _Step:
    if not isinstance(raw, dict):
        raise ScriptError("each script step must be an object")
    step = cast(JsonObject, raw)
    match step.get("type"):
        case "text":
            return TextDelta(_string(step, "text"))
        case "tool_call":
            arguments = step.get("arguments")
            return ToolCall(
                _string(step, "id"),
                _string(step, "name"),
                json.dumps(arguments) if arguments is not None else None,
            )
        case "tool_result":
            is_error = step.get("is_error", False)
            if not isinstance(is_error, bool):
                raise ScriptError("tool_result step field 'is_error' must be a boolean")
            return ToolResult(_string(step, "id"), _string(step, "text"), is_error)
        case "usage":
            return Usage(_tokens(step, "input_tokens"), _tokens(step, "output_tokens"))
        case "wait":
            milliseconds = step.get("milliseconds")
            if not isinstance(milliseconds, int) or isinstance(milliseconds, bool):
                raise ScriptError("wait step needs integer 'milliseconds'")
            if not 0 <= milliseconds <= 60_000:
                raise ScriptError("wait step 'milliseconds' must be between 0 and 60000")
            return milliseconds
        case "approval":
            memory_text = step.get("memory_text")
            if memory_text is not None and not isinstance(memory_text, str):
                raise ScriptError("script step field 'memory_text' must be a string")
            return _ApprovalStep(
                _string(step, "label"),
                _string(step, "allowed_text"),
                _string(step, "denied_text"),
                memory_text,
            )
        case "error":
            code = step.get("code")
            if code not in ERROR_CODES:
                raise ScriptError(f"error step code must be one of: {', '.join(ERROR_CODES)}")
            return Error(cast(ErrorCode, code), _string(step, "message"))
        case other:
            raise ScriptError(f"unknown script step type {other!r}")


def load_script(path: Path) -> tuple[tuple[_Step, ...], ...]:
    """Read and validate the whole script up front, before maxd serves."""
    try:
        raw: JsonValue = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ScriptError(f"cannot read scripted provider file: {error.strerror}") from error
    except json.JSONDecodeError as error:
        raise ScriptError(f"scripted provider file is not valid JSON: {error.msg}") from error
    if not isinstance(raw, dict) or not isinstance(raw.get("turns"), list):
        raise ScriptError('scripted provider file must be {"turns": [[step, ...], ...]}')
    turns: list[tuple[_Step, ...]] = []
    for turn in cast(list[JsonValue], raw["turns"]):
        if not isinstance(turn, list):
            raise ScriptError("each script turn must be a list of steps")
        turns.append(tuple(_parse_step(step) for step in turn))
    if not turns:
        raise ScriptError("scripted provider file has no turns")
    return tuple(turns)


class ScriptedProvider:
    """Replays scripted turns; approval steps go through the real gate."""

    def __init__(
        self,
        turns: tuple[tuple[_Step, ...], ...],
        gate: ApprovalGate,
        tokens: RunTokens,
    ) -> None:
        self._turns = turns
        self._gate = gate
        self._tokens = tokens
        self._next_turn = 0

    async def _approval_event(self, step: _ApprovalStep, mcp: McpConnection | None) -> StreamEvent:
        run = self._tokens.resolve(mcp.token) if mcp is not None else None
        if run is None:
            # No silent fallback: an approval step without a run is a broken
            # script setup, not an owner denial.
            return Error("malformed", "approval step needs a run token")
        if step.memory_text is not None:
            decision = await self._gate.check(
                run,
                "memory_write",
                ToolTarget(
                    "",
                    "memory_write",
                    name="soul",
                    text=step.memory_text,
                    change=LineChange(tuple(step.memory_text.split("\n")), ()),
                ),
            )
        else:
            decision = await self._gate.check(
                run,
                "browser_act",
                ToolTarget("https://mail.example/", "click", "button", step.label),
            )
        return TextDelta(step.allowed_text if decision.allowed else step.denied_text)

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        # The script drives the reply: no model and effort of its own.
        del messages, system_prompt, choice
        if self._next_turn >= len(self._turns):
            yield Error("malformed", "scripted provider ran out of turns")
            return
        turn = self._turns[self._next_turn]
        self._next_turn += 1
        for step in turn:
            if isinstance(step, int):
                await asyncio.sleep(step / 1000)
            elif isinstance(step, _ApprovalStep):
                event = await self._approval_event(step, mcp)
                yield event
                if isinstance(event, Error):
                    return
            else:
                yield step
                if isinstance(step, Error):
                    return
        yield Done()
