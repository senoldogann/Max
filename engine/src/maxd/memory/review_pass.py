"""One memory review pass: tool-free provider call, parse, apply (2c).

Dormant (task 546): nothing calls this yet. Slice 3 owns deciding a
pass may start, reserving the daily count, backing up before dispatch
and wiring this into the launcher's ``memory_review`` work callable,
inside that task, so Stop, the watchdog and shutdown cancel it here.
The snapshot goes as the one user message (escaped as data, keys
visible) under ``REVIEW_SYSTEM_PROMPT``, with no MCP connection: the
model can only answer ops-only JSON. A tool call, an oversize reply,
a provider ``Error`` or a stream ending without ``Done`` rejects the
whole reply (:class:`ReviewPassError`, nothing applied); the launcher
ends such a run as failed, and the cooldown/daily count reserved at
start still stand. What parses applies through the writer as
``actor="review"`` with the snapshot's keys as ``copy_keys`` and
``before_land_check`` as the pre-land seam, against the live file
under the writer lock, so moved lines drop stale and a fact-accounting
violation lands nothing. A still-over-budget file then logs
``memory_over_budget`` here; the caller must not log it again for the
same pass. No memory text reaches a log line or the outcome.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing, nullcontext
from dataclasses import dataclass
from typing import cast

from maxd.memory.entries import parse
from maxd.memory.files import MEMORY_BUDGET_BYTES
from maxd.memory.review import REVIEW_SYSTEM_PROMPT, log_over_budget, review_prompt
from maxd.memory.review_accounting import before_land_check
from maxd.memory.review_ops import parse_review_reply
from maxd.memory.writer import MemoryWriter
from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.providers.base import (
    ChatMessage,
    Done,
    Error,
    Provider,
    ProviderEvent,
    TextDelta,
    ToolCall,
)

_LOG = logging.getLogger(__name__)

#: Reply cap in characters, as ``PrivateReply`` caps a text job: far
#: past twelve legal ops, so only a runaway reply ever reaches it.
MAX_REVIEW_REPLY_CHARS = 65_536


class ReviewPassError(ValueError):
    """Reply rejected whole, nothing applied; ``code`` names why (a
    provider error code, ``tool_call``, ``reply_too_long`` or
    ``stream_ended``) without carrying reply or memory text."""

    def __init__(self, code: str) -> None:
        super().__init__(f"memory review pass rejected: {code}")
        self.code = code


@dataclass(frozen=True, slots=True)
class ReviewPassOutcome:
    """What one finished pass did, in counts and sizes only."""

    landed: int
    parse_dropped: int
    dropped_reasons: tuple[str, ...]
    size_bytes: int
    over_budget: bool


async def _reply(provider: Provider, snapshot: str, choice: ModelChoice) -> str:
    """The provider's ops-only reply text, or reject it whole."""
    messages = [ChatMessage("user", review_prompt(snapshot))]
    events = provider.stream(messages, REVIEW_SYSTEM_PROMPT, None, choice)
    # Close a generator stream on every exit (reject, cancel) so the
    # provider process behind it stops with the pass, as run_stream does.
    cleanup = (
        aclosing(cast(AsyncGenerator[ProviderEvent], events))
        if isinstance(events, AsyncGenerator)
        else nullcontext(events)
    )
    chunks: list[str] = []
    size = 0
    async with cleanup as stream:
        async for event in stream:
            if isinstance(event, ToolCall):
                raise ReviewPassError("tool_call")
            if isinstance(event, Error):
                raise ReviewPassError(event.code)
            if isinstance(event, Done):
                return "".join(chunks)
            if isinstance(event, TextDelta):
                size += len(event.text)
                if size > MAX_REVIEW_REPLY_CHARS:
                    raise ReviewPassError("reply_too_long")
                chunks.append(event.text)
            # Usage and the rest carry no reply text; ignore them.
    raise ReviewPassError("stream_ended")


async def run_review_pass(
    provider: Provider,
    writer: MemoryWriter,
    snapshot: str,
    *,
    choice: ModelChoice = CLI_DEFAULT,
    budget_bytes: int = MEMORY_BUDGET_BYTES,
    read_at: int | None = None,
) -> ReviewPassOutcome:
    """Run one pass over ``snapshot`` and land what survives checking.

    ``choice`` is the model the caller resolved (slice 3 passes the
    settings choice); ``read_at`` is the erase generation the snapshot
    was read under, forwarded to the writer so an erase mid-pass
    refuses the write instead of resurrecting reviewed lines. A reply
    that parses to no ops still goes through the writer, so the
    outcome's size — and the over-budget log — describe the live file,
    not the possibly stale snapshot.
    """
    try:
        reply = await _reply(provider, snapshot, choice)
    except ReviewPassError as error:
        _LOG.warning("memory_review_pass_failed", extra={"code": error.code})
        raise
    parsed = parse_review_reply(reply, snapshot)
    copy_keys = frozenset(entry.key for entry in parse(snapshot).entries)
    outcome = await asyncio.to_thread(
        lambda: writer.apply(
            parsed.ops,
            actor="review",
            owner_messages=(),
            copy_keys=copy_keys,
            read_at=read_at,
            before_land=before_land_check,
        )
    )
    size = len(outcome.snapshot.data)
    over = log_over_budget(size, budget_bytes)
    result = ReviewPassOutcome(
        landed=len(outcome.applied.rows),
        parse_dropped=parsed.dropped,
        dropped_reasons=tuple(drop.reason for drop in outcome.applied.dropped),
        size_bytes=size,
        over_budget=over,
    )
    _LOG.info(
        "memory_review_pass_finished",
        extra={
            "landed": result.landed,
            "parse_dropped": result.parse_dropped,
            "dropped_reasons": list(result.dropped_reasons),
            "size_bytes": size,
            "over_budget": over,
        },
    )
    return result


__all__ = [
    "MAX_REVIEW_REPLY_CHARS",
    "ReviewPassError",
    "ReviewPassOutcome",
    "run_review_pass",
]
