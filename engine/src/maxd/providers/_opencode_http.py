"""OpenCode Go HTTP transport. Retries stop before replaying visible output."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast

import httpx

from ._opencode_stream import GoEvent, GoStream, InvalidGoStream

COMPLETIONS_URL = "https://opencode.ai/inference/go/openai/v1/chat/completions"
USAGE_URL = "https://opencode.ai/inference/go/v1/usage"
_LOG = logging.getLogger(__name__)
type FailureKind = Literal["auth", "entitlement", "quota", "transient", "protocol"]
type Window = Literal["rolling", "weekly", "monthly"]


@dataclass(frozen=True)
class QuotaWindow:
    window: Window
    resets_at: str | None


class GoFailure(Exception):
    """Sanitized failure; upstream errors and request data are never interpolated."""

    def __init__(
        self, kind: FailureKind, status: int | None, windows: tuple[QuotaWindow, ...]
    ) -> None:
        super().__init__(f"OpenCode Go {kind} failure")
        self.kind: FailureKind = kind
        self.status = status
        self.windows = windows


def quota_windows(value: object) -> tuple[QuotaWindow, ...]:
    document = _mapping(value)
    usage = _mapping(document.get("usage"))
    result: list[QuotaWindow] = []
    windows: tuple[Window, ...] = ("rolling", "weekly", "monthly")
    for window in windows:
        meter = _mapping(usage.get(window))
        if meter.get("status") != "rate-limited":
            continue
        reset = meter.get("resetsAt")
        stamp = None
        if isinstance(reset, str) and len(reset) <= 40:
            try:
                parsed = datetime.fromisoformat(reset)
                if parsed.tzinfo is not None:
                    stamp = parsed.isoformat()
            except ValueError:
                pass
        result.append(QuotaWindow(window, stamp))
    return tuple(result)


def _mapping(value: object) -> dict[str, object]:
    return cast(dict[str, object], value) if isinstance(value, dict) else {}


async def _quota(client: httpx.AsyncClient, headers: dict[str, str]) -> tuple[QuotaWindow, ...]:
    try:
        response = await client.get(USAGE_URL, headers=headers, timeout=3, follow_redirects=False)
        if response.status_code == 200:
            return quota_windows(response.json())
    except (httpx.RequestError, ValueError, RecursionError):
        pass
    return ()


async def _check_status(
    response: httpx.Response, client: httpx.AsyncClient, headers: dict[str, str]
) -> None:
    status = response.status_code
    if status == 200:
        return
    if status == 401:
        raise GoFailure("auth", status, ())
    if status == 403:
        raise GoFailure("entitlement", status, ())
    if status == 429:
        await response.aclose()
        raise GoFailure("quota", status, await _quota(client, headers))
    if 500 <= status < 600:
        raise GoFailure("transient", status, ())
    raise GoFailure("protocol", status, ())


_MAX_ROUND_BYTES = 2 * 1024 * 1024


async def _bounded_lines(response: httpx.Response) -> AsyncGenerator[str]:
    """Bound even a single SSE line with no delimiter; require UTF-8 SSE."""
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise InvalidGoStream("Compressed provider tool rounds are not supported")
    total = 0
    pending = bytearray()
    try:
        async for part in response.aiter_bytes():
            total += len(part)
            if total > _MAX_ROUND_BYTES:
                raise InvalidGoStream("Provider round exceeded its byte limit")
            start = 0
            while (end := part.find(b"\n", start)) != -1:
                pending.extend(part[start:end])
                yield pending.removesuffix(b"\r").decode("utf-8")
                pending.clear()
                start = end + 1
            pending.extend(part[start:])
        if pending:
            yield pending.removesuffix(b"\r").decode("utf-8")
    except UnicodeError:
        raise InvalidGoStream("Provider round was not UTF-8") from None


async def stream_go(
    client: httpx.AsyncClient,
    key: str,
    payload: dict[str, object],
    *,
    retry: bool = True,
    bounded: bool = False,
) -> AsyncGenerator[GoEvent]:
    if not key:
        raise GoFailure("auth", None, ())
    headers = {"Authorization": f"Bearer {key}", "Accept": "text/event-stream"}
    if bounded:
        headers["Accept-Encoding"] = "identity"
    body = {**payload, "stream": True, "stream_options": {"include_usage": True}}
    backoff = (0.25, 0.5, None) if retry else (None,)
    for attempt, delay in enumerate(backoff, start=1):
        output = False
        try:
            async with client.stream(
                "POST", COMPLETIONS_URL, headers=headers, json=body, follow_redirects=False
            ) as response:
                await _check_status(response, client, headers)
                decoder = GoStream()
                lines = _bounded_lines(response) if bounded else response.aiter_lines()
                async for line in lines:
                    for event in decoder.feed(line):
                        output = True
                        yield event
                    if decoder.done:
                        return
                decoder.end()
        except InvalidGoStream:
            raise GoFailure("protocol", None, ()) from None
        except (httpx.RequestError, GoFailure) as error:
            failure = error if isinstance(error, GoFailure) else GoFailure("transient", None, ())
            if failure.kind != "transient":
                raise
            retry = not output and delay is not None
            _LOG.warning(
                "opencode_go_transient_failure",
                extra={"attempt": attempt, "status": failure.status, "retry": retry},
            )
            if output or delay is None:
                raise failure from None
            await asyncio.sleep(delay)
