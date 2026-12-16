"""When one memory reflection pass may start: the pure decision (task 544).

The adapter reads the conversation, policy, daily count and failure row
(slice 1 tables) into a :class:`TriggerState` and acts on the decision:
run through the launcher's ``memory_reflection(work)`` seam, wait until
``retry_at``, or skip. A policy skip (Memory Ask or Block) never advances
the watermark and never consumes a daily pass; two failures at one
watermark advance it to the failed selection's stored
``examined_through`` instead of running a third time. The decision is
fail-closed: only conversation kinds ``chat``/``schedule`` and only a
Memory policy of exactly ``allow`` can run, so an unknown kind or an
unreadable/mis-cased policy value skips rather than reflecting. The
120-second run cap is slice 1's watchdog, not this module's.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

QUIET = timedelta(minutes=30)
MAX_PASSES_PER_DAY = 12
MAX_FAILURES = 2


@dataclass(frozen=True, slots=True)
class TriggerState:
    """Everything the decision needs, read by the adapter beforehand.

    ``day_ends_at`` is the end of the owner's local day, the boundary the
    daily count resets at; ``memory_effective`` is the resolved Memory
    policy (``allow`` / ``ask`` / ``block``), an unreadable policy read
    as ``block`` by the adapter, matching the tidy precedent.
    ``failure_examined_through`` is the ``examined_through`` stored on
    the failure row: where the watermark moves when failures run out,
    so the advance target survives a restart between the second
    failure and the advance. Watermarks are ``(created_at, id)`` pairs
    (the stored contract from slice 1): ``watermark_id``,
    ``newest_owner_id`` and ``failure_examined_through_id`` carry the id
    half, ``""`` for a stored NULL, and every comparison uses the pair
    so a same-timestamp message after the watermark counts as new.
    """

    kind: str  # conversation kind: chat, schedule or engine
    watermark: datetime
    newest_owner_at: datetime | None
    last_message_at: datetime | None
    passes_today: int
    failures: int  # failed passes at the current watermark
    memory_effective: str
    in_flight: bool
    shutting_down: bool
    day_ends_at: datetime
    watermark_id: str = ""
    newest_owner_id: str = ""
    failure_examined_through: datetime | None = None
    failure_examined_through_id: str = ""


@dataclass(frozen=True, slots=True)
class TriggerDecision:
    """Run, wait until ``retry_at``, or skip; reason names are log-safe."""

    action: Literal["run", "wait", "skip"]
    reason: str
    retry_at: datetime | None = None
    advance_watermark: bool = False
    # Where to advance to when advance_watermark; the adapter writes
    # this (created_at, id) pair as the new watermark and clears the
    # failure row.
    advance_to: datetime | None = None
    advance_to_id: str | None = None


def decide(state: TriggerState, now: datetime) -> TriggerDecision:
    """Whether a reflection pass starts now, in the design's check order."""
    if state.kind == "engine":
        return TriggerDecision("skip", "engine_conversation")
    if state.kind not in ("chat", "schedule"):
        return TriggerDecision("skip", "unknown_conversation_kind")
    if state.shutting_down:
        return TriggerDecision("skip", "shutting_down")
    if state.in_flight:
        return TriggerDecision("wait", "in_flight")
    if state.memory_effective != "allow":
        known = state.memory_effective in ("ask", "block")
        return TriggerDecision(
            "skip", f"policy_{state.memory_effective}" if known else "policy_unknown"
        )
    watermark = (state.watermark, state.watermark_id)
    if state.newest_owner_at is None or (state.newest_owner_at, state.newest_owner_id) <= watermark:
        return TriggerDecision("skip", "nothing_new")
    if state.failures >= MAX_FAILURES:
        target = state.failure_examined_through
        if target is not None and (target, state.failure_examined_through_id) > watermark:
            return TriggerDecision(
                "skip",
                "failures_exhausted",
                advance_watermark=True,
                advance_to=target,
                advance_to_id=state.failure_examined_through_id,
            )
        # No stored target (or a stale one): never guess where to
        # advance to. The adapter logs this and clears/repairs the
        # failure row; reflecting again would re-spend the pass.
        return TriggerDecision("skip", "failures_exhausted")
    if state.last_message_at is not None and now - state.last_message_at < QUIET:
        return TriggerDecision("wait", "not_quiet", retry_at=state.last_message_at + QUIET)
    if state.passes_today >= MAX_PASSES_PER_DAY:
        return TriggerDecision("wait", "daily_cap", retry_at=state.day_ends_at)
    return TriggerDecision("run", "due")
