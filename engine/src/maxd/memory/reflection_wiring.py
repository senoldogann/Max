"""The reflection trigger loop and one pass, wired (task 544 final slice).

Every minute: read quiet candidates, ask the pure trigger, dispatch at
most one pass through the launcher's ``memory_reflection`` entry, so
Stop, stop-all, the watchdog and shutdown reach it there; the provider
is called nowhere else. The daily pass is claimed before dispatch and
refunded only when the pass provably never started; an unknown launch
failure keeps the claim, anti-loop, as the review does. Shadow records
proposed rows and never writes the file; on applies through the writer.
Success advances the watermark; a failure counts against it and fails
the run; a cancel records no failure. Logs carry reasons/counts only.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable, Coroutine
from contextlib import aclosing, nullcontext
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from functools import partial
from typing import Any, cast
from uuid import uuid4

from maxd.engine_closing import EngineClosing
from maxd.erase_generation import ERASE_GENERATION
from maxd.memory.entries import key_hash, parse
from maxd.memory.files import MemoryFiles
from maxd.memory.reflection_input import Selection, prompt_entries, select_input
from maxd.memory.reflection_ops import CheckedOps, check_ops
from maxd.memory.reflection_prompt import parse_reply, reflection_prompt
from maxd.memory.reflection_recorder import record_shadow_pass
from maxd.memory.reflection_trigger import decide
from maxd.memory.writer import MemoryWriter
from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.providers.base import (
    Done,
    Error,
    Provider,
    ProviderEvent,
    ProviderPrompt,
    TextDelta,
    ToolCall,
)
from maxd.settings import ReflectionMode
from maxd.store.memory_history import MemoryHistoryStore
from maxd.store.memory_proposed import MemoryProposedStore
from maxd.store.memory_reflection import MemoryReflectionStore, ReflectionCandidate

_LOG = logging.getLogger(__name__)
TICK_SECONDS = 60.0
MAX_REPLY_CHARS = 65_536

type ReflectionWork = Callable[[], Coroutine[Any, Any, None]]
#: Start work as a reflection run; None while a background pass is in
#: flight or paused (the launcher seam).
type ReflectionDispatch = Callable[[ReflectionWork], str | None]


def _local_now() -> datetime:
    return datetime.now().astimezone()


@dataclass(slots=True)
class MemoryReflection:
    """Starts at most one reflection pass at a time; see module docstring."""

    files: MemoryFiles
    writer: MemoryWriter
    provider: Provider
    store: MemoryReflectionStore
    proposed: MemoryProposedStore
    history: MemoryHistoryStore
    policy: Callable[[], str]
    dispatch: ReflectionDispatch
    refuse: Callable[[], None]
    mode: ReflectionMode = "shadow"
    choice: Callable[[], ModelChoice] = lambda: CLI_DEFAULT
    now: Callable[[], datetime] = _local_now
    _logged_skips: set[tuple[str, str, str]] = field(default_factory=set, init=False)

    async def run_forever(self) -> None:
        """Tick, then sleep; the lifespan cancels this loop at shutdown."""
        while True:
            try:
                self.tick()
            except Exception as error:  # one bad tick never kills the loop
                _LOG.warning(
                    "memory_reflection_tick_failed",
                    extra={"error": type(error).__name__},
                    exc_info=True,
                )
            await asyncio.sleep(TICK_SECONDS)

    def tick(self) -> None:
        """One sweep: advance exhausted failures, dispatch one due pass."""
        try:
            self.refuse()
        except EngineClosing:
            return
        now = self.now()
        day_ends = datetime.combine(now.date() + timedelta(days=1), time.min, tzinfo=now.tzinfo)
        for candidate in self.store.candidates(now, now.date()):
            state = candidate.trigger_state(memory_effective=self.policy(), in_flight=False,
                                            shutting_down=False, day_ends_at=day_ends)  # fmt: skip
            decision = decide(state, now)
            if decision.advance_watermark and decision.advance_to is not None:
                self.store.advance_watermark(candidate.conversation_id, decision.advance_to,
                                             decision.advance_to_id)  # fmt: skip
                _LOG.info("memory_reflection_watermark_advanced", extra={"reason": decision.reason})
                continue
            if decision.action != "run":
                self._log_skip(candidate, decision.reason)
                continue
            if not self.store.claim_pass(now.date(), now):
                return  # the daily cap was taken between decide and claim
            try:
                run_id = self.dispatch(partial(self._run, candidate, uuid4().hex, now))
            except EngineClosing:
                self.store.refund_pass(now.date(), now)
                return
            except Exception:
                # The pass never started, so the claimed daily pass goes back.
                self.store.refund_pass(now.date(), now)
                _LOG.exception("memory_reflection_start_failed")
                return
            if run_id is None:
                self.store.refund_pass(now.date(), now)
                _LOG.info("memory_reflection_dispatch_busy")
            return  # one pass per tick; the shared slot serializes anyway

    def _log_skip(self, candidate: ReflectionCandidate, reason: str) -> None:
        """Policy skips are logged once per watermark, not every minute."""
        key = (candidate.conversation_id, reason, candidate.watermark_id)
        if reason.startswith("policy_") and key not in self._logged_skips:
            self._logged_skips.add(key)
            _LOG.info("memory_reflection_skipped", extra={"reason": reason})

    async def _run(self, candidate: ReflectionCandidate, batch: str, claimed: datetime) -> None:
        if self.policy() != "allow":
            self.store.refund_pass(claimed.date(), self.now())
            _LOG.info("memory_reflection_skipped", extra={"reason": "policy_changed"})
            return
        messages = self.store.owner_messages(candidate.conversation_id, candidate.watermark,
                                             candidate.watermark_id)  # fmt: skip
        selection = select_input(messages, candidate.watermark, candidate.watermark_id)
        if selection.examined_through is None:
            self.store.refund_pass(claimed.date(), self.now())
            return
        try:
            completed = await self._pass(candidate, batch, selection)
        except asyncio.CancelledError:
            raise  # Stop, stop-all, watchdog, shutdown: not a failure
        except Exception as error:
            failures = self.store.record_failure(
                candidate.conversation_id, candidate.watermark, candidate.watermark_id,
                selection.examined_through, selection.examined_through_id, self.now())  # fmt: skip
            _LOG.warning(
                "memory_reflection_pass_failed",
                extra={"error": type(error).__name__, "failures": failures},
            )
            raise
        if completed:
            self.store.advance_watermark(candidate.conversation_id, selection.examined_through,
                                         selection.examined_through_id)  # fmt: skip

    async def _pass(self, candidate: ReflectionCandidate, batch: str, selection: Selection) -> bool:
        read_at = ERASE_GENERATION.current()
        file_text = self.files.snapshot("memory").data.decode("utf-8")
        proposed: tuple[Any, ...] = ()
        checked = CheckedOps((), ())
        copy_keys: frozenset[str] | None = None
        if selection.messages:
            saved = self.store.chat_saved_key_hashes(candidate.conversation_id)
            chat_saved = frozenset(
                e.key for e in parse(file_text).entries if key_hash(e.key) in saved
            )
            copy, saved_keys, copy_keys = prompt_entries(file_text, chat_saved)
            prompt = reflection_prompt(copy, saved_keys, selection.owner_messages)
            proposed = parse_reply(await self._reply(prompt))
            checked = check_ops(proposed, file_text=file_text, key_state=self.history.key_state(),
                                today=self.now().date(), owner_messages=selection.owner_messages,
                                copy_keys=copy_keys)  # fmt: skip
        # An all-paste selection still records its capture row in shadow.
        if ERASE_GENERATION.current() != read_at:
            _LOG.info("memory_reflection_skipped", extra={"reason": "erased"})
            return False
        if self.mode == "shadow":
            record_shadow_pass(self.proposed, candidate.conversation_id, batch, checked,
                               proposed_count=len(proposed), file_text=file_text,
                               now=self.now())  # fmt: skip
        elif checked.accepted:
            ops = tuple(accepted.op for accepted in checked.accepted)
            await asyncio.to_thread(lambda: self.writer.apply(
                ops, actor="reflection", owner_messages=selection.owner_messages,
                copy_keys=copy_keys, read_at=read_at))  # fmt: skip
        _LOG.info(
            "memory_reflection_pass_finished",
            extra={"proposed": len(proposed), "accepted": len(checked.accepted)},
        )
        return True

    async def _reply(self, prompt: ProviderPrompt) -> str:
        """The provider's ops-only reply text, or reject it whole."""
        events = self.provider.stream(prompt.history, prompt.system, None, self.choice())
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
                    raise ValueError("tool_call")
                if isinstance(event, Error):
                    raise ValueError(event.code)
                if isinstance(event, Done):
                    return "".join(chunks)
                if isinstance(event, TextDelta):
                    size += len(event.text)
                    if size > MAX_REPLY_CHARS:
                        raise ValueError("reply_too_long")
                    chunks.append(event.text)
        raise ValueError("stream_ended")
