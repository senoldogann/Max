"""Deliver planned Live Activity pushes, one device at a time (task 617).

Dormant slice-2 wiring: nothing constructs this yet. Holds the newest
eligible run, each device's last accepted state, and a failure backoff;
executes ``live_activity_plan`` decisions over slice 1's token store,
sending with its ``liveactivity`` push options at the planner's
priority.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from typing import Protocol

from maxd.notify.live_activity import LiveActivityState, start_payload, update_payload
from maxd.notify.live_activity_plan import (
    ActivityCandidate,
    ActivityDecision,
    SentActivity,
    TokenAvailability,
    eligible,
    plan_activity,
)
from maxd.notify.sender import Delivery, PushOptions, PushSender
from maxd.store.live_activity_tokens import LiveActivityRow, LiveActivityTarget

logger = logging.getLogger(__name__)

EXPIRATION_SECONDS = 15 * 60
BACKOFF_FIRST_SECONDS = 30
BACKOFF_CAP_SECONDS = 5 * 60


type _Rows = dict[tuple[int, str], LiveActivityRow]
type _Target = LiveActivityTarget | LiveActivityRow


class ActivityTokenStore(Protocol):
    def start_targets(self) -> Sequence[LiveActivityTarget]: ...

    def activity_rows(self) -> Sequence[LiveActivityRow]: ...

    def delete_activity(self, device_id: int, run_id: str) -> None: ...

    def forget_start_token(self, token: str) -> None: ...


class LiveActivityDelivery:
    def __init__(self, sender: PushSender, store: ActivityTokenStore, clock: Callable[[], int]):
        self._sender = sender
        self._store = store
        self._clock = clock
        self._desired: ActivityCandidate | None = None
        self._sent: dict[int, SentActivity] = {}
        #: device_id -> gone/ended run there; never re-start it.
        self._gone: dict[int, str] = {}
        #: device_id -> (retry not before, next delay, bypass spent).
        self._backoff: dict[int, tuple[int, int, bool]] = {}
        self._lock = asyncio.Lock()

    @property
    def active(self) -> bool:
        """True while a tick could still change anything (slice 2c)."""
        desired_live = self._desired is not None and not self._desired.state.is_terminal
        return desired_live or bool(self._sent)

    def observe(
        self, candidate: ActivityCandidate | None, *, pruned_run_id: str | None = None
    ) -> bool:
        """Register newest run state; older runs never take it back.

        ``None`` compare-and-clears only the still-desired pruned run.
        """
        if candidate is None:
            if self._desired is None or self._desired.run_id != pruned_run_id:
                return False
            self._desired = None
            return True
        if not eligible(candidate.origin, candidate.owner_visible):
            return False
        if self._desired is not None and candidate.sequence < self._desired.sequence:
            return False
        self._desired = candidate
        return True

    async def reconcile(self) -> None:
        """Plan/send per device, sequential under one lock. Never raises."""
        async with self._lock:
            # Snapshot desired: observe() may land mid-await (race tests).
            desired = self._desired
            try:
                starts = {target.device_id: target for target in self._store.start_targets()}
                rows = {(row.device_id, row.run_id): row for row in self._store.activity_rows()}
            except Exception as error:
                logger.warning("live_activity_store_failed", extra={"error": type(error).__name__})
                return
            devices = sorted(set(starts) | {device for device, _ in rows} | set(self._sent))
            for device_id in devices:
                await self._reconcile_device(device_id, starts.get(device_id), rows, desired)

    async def end_row(
        self, row: LiveActivityRow, state: LiveActivityState, dismissal_seconds: int
    ) -> bool:
        """End an activity row the planner does not own (task 617 layer 7).

        Startup-sweep and late-token rows have no sent record; a live
        sent record refuses, so reconcile stays the single ender there.
        Backoff (with its one end bypass) and outcome handling are the
        reconcile path's: ``sent``/``unregistered`` delete the row,
        ``failed`` keeps it. Never raises.
        """
        decision = ActivityDecision(
            "end",
            row.run_id,
            state,
            priority=10,
            dismissal_seconds=dismissal_seconds,
            delete_row=True,
        )
        async with self._lock:
            sent = self._sent.get(row.device_id)
            if sent is not None and sent.run_id == row.run_id and not sent.ended:
                return False
            now = self._clock()
            if self._backed_off(row.device_id, now, (decision,)):
                return False
            return await self._execute(
                row.device_id, decision, None, {(row.device_id, row.run_id): row}, now, None
            )

    async def _reconcile_device(
        self,
        device_id: int,
        start: LiveActivityTarget | None,
        rows: _Rows,
        desired: ActivityCandidate | None,
    ) -> None:
        now = self._clock()
        sent = self._sent.get(device_id)
        tokens = TokenAvailability(
            start=start is not None,
            sent_update=sent is not None and (device_id, sent.run_id) in rows,
            desired_update=desired is not None and (device_id, desired.run_id) in rows,
        )
        if sent is None and desired is not None and self._gone.get(device_id) == desired.run_id:
            return
        decisions = plan_activity(sent, desired, now=now, tokens=tokens)
        if not decisions or self._backed_off(device_id, now, decisions):
            return
        for decision in decisions:
            if not await self._execute(device_id, decision, start, rows, now, desired):
                # Failed end/delete: no replacement start overwriting it.
                return

    def _backed_off(
        self, device_id: int, now: int, decisions: tuple[ActivityDecision, ...]
    ) -> bool:
        """Backoff holds, except one asking/end bypass per failure streak."""
        until, delay, spent = self._backoff.get(device_id, (0, BACKOFF_FIRST_SECONDS, False))
        if now >= until:
            return False
        if spent or not any(d.action == "end" or d.state.phase == "asking" for d in decisions):
            return True
        self._backoff[device_id] = (until, delay, True)
        return False

    async def _execute(
        self,
        device_id: int,
        decision: ActivityDecision,
        start: LiveActivityTarget | None,
        rows: _Rows,
        now: int,
        desired: ActivityCandidate | None,
    ) -> bool:
        if decision.action == "forget":
            # Delete failure keeps the record; next reconcile retries.
            if not self._delete_row(device_id, decision.run_id):
                return False
            self._clear_sent(device_id, decision.run_id)
            return True
        target = start if decision.action == "start" else rows.get((device_id, decision.run_id))
        if target is None:
            return False
        outcome = await self._send(decision, target, now, desired)
        if outcome == "failed":
            _, delay, spent = self._backoff.get(device_id, (0, BACKOFF_FIRST_SECONDS, False))
            self._backoff[device_id] = (now + delay, min(delay * 2, BACKOFF_CAP_SECONDS), spent)
            return False
        self._backoff.pop(device_id, None)
        if outcome == "unregistered":
            return self._forget_gone(device_id, decision, target, now)
        if decision.action == "end":
            # Delete failure: keep an ended record to retry the delete.
            if not self._delete_row(device_id, decision.run_id):
                self._sent[device_id] = SentActivity(decision.run_id, decision.state, now, True)
                return False
            self._clear_sent(device_id, decision.run_id)
        else:
            self._sent[device_id] = SentActivity(decision.run_id, decision.state, now)
        return True

    async def _send(
        self,
        decision: ActivityDecision,
        target: _Target,
        now: int,
        desired: ActivityCandidate | None,
    ) -> Delivery:
        if decision.action == "start":
            # Snapshot candidate, never self._desired (mid-await race).
            assert desired is not None and desired.run_id == decision.run_id
            payload = start_payload(
                decision.state,
                run_id=decision.run_id,
                conversation_id=desired.conversation_id,
                timestamp=now,
            )
        else:
            payload = update_payload(
                decision.state, timestamp=now, dismissal_seconds=decision.dismissal_seconds or 0
            )
        options = PushOptions(
            expiration=now + EXPIRATION_SECONDS,
            collapse_id=decision.run_id,
            push_type="liveactivity",
            priority=decision.priority,
        )
        try:
            return await self._sender.send(target.token, target.environment, options, payload)
        except Exception as error:
            logger.warning("live_activity_send_failed", extra={"error": type(error).__name__})
            return "failed"

    def _forget_gone(
        self, device_id: int, decision: ActivityDecision, target: _Target, now: int
    ) -> bool:
        if decision.action == "start":
            try:
                self._store.forget_start_token(target.token)
            except Exception as error:
                logger.warning("live_activity_store_failed", extra={"error": type(error).__name__})
            return True
        if self._delete_row(device_id, decision.run_id):
            self._clear_sent(device_id, decision.run_id)
            return True
        # Ended record: planner replans forget, delete retries; clearing
        # sent would orphan the row behind the gone guard.
        self._sent[device_id] = SentActivity(decision.run_id, decision.state, now, ended=True)
        return False

    def _delete_row(self, device_id: int, run_id: str) -> bool:
        try:
            self._store.delete_activity(device_id, run_id)
        except Exception as error:
            logger.warning("live_activity_store_failed", extra={"error": type(error).__name__})
            return False
        return True

    def _clear_sent(self, device_id: int, run_id: str) -> None:
        self._gone[device_id] = run_id
        sent = self._sent.get(device_id)
        if sent is not None and sent.run_id == run_id:
            del self._sent[device_id]
