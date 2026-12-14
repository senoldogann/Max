"""OpenCode Go adapter for Max's shared provider stream."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import aclosing
from datetime import datetime

import httpx

from maxd.attachments.render import (
    EARLIER,
    LATEST,
    UnreadableAttachment,
    new_nonce,
    turn_with_files,
)
from maxd.model_choice import ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    McpConnection,
    ProviderEvent,
    StreamEvent,
    TextDelta,
    ToolCall,
    Usage,
)

from ._opencode_http import GoFailure, QuotaWindow, stream_go
from ._opencode_stream import GoDone, GoText, GoTool
from .secrets import SecretReadError, Secrets

_ENV_KEY = "MAX_OPENCODE_GO_KEY"


class OpenCodeGo:
    def __init__(
        self,
        client: httpx.AsyncClient,
        secrets: Secrets,
        model: str,
        tools: Sequence[Mapping[str, object]],
    ) -> None:
        self._client = client
        self._secrets = secrets
        self._model = model
        self._tools = [dict(tool) for tool in tools]

    async def stream(
        self,
        messages: list[ChatMessage],
        system_prompt: str,
        mcp: McpConnection | None,
        choice: ModelChoice,
    ) -> AsyncIterator[ProviderEvent]:
        # This provider's model is the configured one; it never takes another
        # from a run, so a schedule's Claude model cannot change it silently.
        del choice
        try:
            key = await self._secrets.get("opencode-go", _ENV_KEY)
        except SecretReadError as error:
            yield Error("unavailable", str(error))
            return
        if key is None:
            yield Error("auth", "OpenCode Go API key is not configured.")
            return
        nonce = new_nonce()
        try:
            chat_messages = [
                {"role": message.role, "content": _content(message, position, len(messages), nonce)}
                for position, message in enumerate(messages)
            ]
        except UnreadableAttachment as error:
            yield Error("unavailable", str(error))
            return
        if system_prompt:
            chat_messages.insert(0, {"role": "system", "content": system_prompt})
        payload: dict[str, object] = {"model": self._model, "messages": chat_messages}
        if self._tools:
            payload["tools"] = self._tools
        try:
            async with aclosing(stream_go(self._client, key, payload)) as stream:
                async for event in stream:
                    if isinstance(event, GoText):
                        yield TextDelta(event.text)
                    elif isinstance(event, GoTool):
                        yield ToolCall(
                            event.id, event.name, json.dumps(event.arguments, separators=(",", ":"))
                        )
                    else:
                        for final_event in _finish(event):
                            yield final_event
        except GoFailure as failure:
            yield _error(failure)


def _content(message: ChatMessage, position: int, count: int, nonce: str) -> str:
    """One turn's text, with any text file it carried fenced in front of it.

    OpenCode Go's chat request carries text only, so a text attachment travels
    as fenced untrusted text. An earlier message's image or PDF is a stub that
    names it; the newest message's never reaches this provider, because the
    message call refuses those before a run starts.
    """
    turn = LATEST if position == count - 1 else EARLIER
    return turn_with_files(message.text, message.attachments, turn, nonce)


def _count(usage: Mapping[str, object], key: str) -> int | None:
    value = usage.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def _finish(event: GoDone) -> tuple[StreamEvent, ...]:
    usage: tuple[StreamEvent, ...] = ()
    if event.usage is not None:
        usage = (
            Usage(_count(event.usage, "prompt_tokens"), _count(event.usage, "completion_tokens")),
        )
    if event.finish_reason in {"stop", "tool_calls"}:
        return (*usage, Done())
    if event.finish_reason == "length":
        return (*usage, Error("malformed", "OpenCode Go reached its output limit."))
    if event.finish_reason == "content_filter":
        return (*usage, Error("malformed", "OpenCode Go stopped without a usable answer."))
    return (*usage, Error("malformed", "OpenCode Go returned an unknown finish reason."))


def _blocked_until(windows: tuple[QuotaWindow, ...]) -> int | None:
    """The epoch second the provider answers again: the latest reset among
    the used-up windows, since the run stays blocked until every one of
    them resets. None when any used-up window did not say when it resets.

    ``quota_windows`` keeps only timezone-aware ISO stamps, so each one
    parses as written.
    """
    known = [window.resets_at for window in windows if window.resets_at is not None]
    if not known or len(known) != len(windows):
        return None
    return max(int(datetime.fromisoformat(stamp).timestamp()) for stamp in known)


def _error(failure: GoFailure) -> Error:
    match failure.kind:
        case "auth":
            return Error("auth", "OpenCode Go rejected the API key.")
        case "entitlement":
            return Error(
                "entitlement", "The key does not have access to OpenCode Go or this model."
            )
        case "quota":
            message = "OpenCode Go usage is limited."
            if failure.windows:
                limits = [
                    f"{window.window} resets at {window.resets_at}"
                    if window.resets_at
                    else window.window
                    for window in failure.windows
                ]
                message = f"{message} {', '.join(limits)}."
            return Error("quota", message, resets_at=_blocked_until(failure.windows))
        case "transient":
            return Error("transient", "OpenCode Go did not complete the request. Try again.")
        case "protocol":
            return Error("malformed", "OpenCode Go returned an incomplete or invalid reply.")
