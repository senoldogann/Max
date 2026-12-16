"""The memory review trigger: decide, reserve, dispatch, finish (546).

Slice 3's state machine, wired by the app factory (task 546 final
wiring): :meth:`MemoryReview.changed` is the committed-write listener
on both memory writers (chat tools and owner saves), ``dispatch`` is
the launcher's ``memory_review`` entry (adapting its work callable),
``refuse`` is ``refuse_when_closing``, the choice is the settings
model choice, and the last tidy finish feeds the cooldown refresh.
The old tidy code remains only until the removal slices; nothing
triggers it on this path.

One pass, in order: decide on the committed snapshot (pure
``decide_review`` over persisted state); Ask/Block skip and log, with
no backup and no daily count; cooldown skip arms one recheck timer;
a start re-reads and re-decides under the write lock (a stale snapshot
never starts a pass), reserves the daily count, backs up under the
same lock (a forget cannot slip between snapshot and backup), then
dispatches the 2c provider pass inside the launcher-owned task, so
Stop, stop-all, the watchdog and shutdown cancel it there. A dispatch
that provably never started (``None`` while a background pass is in
flight or paused, or a closing refusal) releases the reservation; an
unknown launch failure keeps it and stamps the finish, anti-loop.

Finish handling owns what 2c does not: stamp ``last_finished_at`` on
any finish, and re-evaluate once — still over budget arms the
cooldown recheck. The over-budget log itself is 2c's on a finished
pass and is never repeated here; on a failed or cancelled pass 2c
logged no such line, so the finish logs it from the live file size.
The review's own write never re-triggers (the writer seam excludes
it); this finish re-evaluation is the one follow-up.
"""

import asyncio
import contextlib
import logging
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from maxd.engine_closing import EngineClosing
from maxd.erase_generation import ERASE_GENERATION
from maxd.memory.backups import BACKUP_DIR_NAME, back_up
from maxd.memory.entries import parse
from maxd.memory.files import MEMORY_BUDGET_BYTES, MemoryFiles, MemorySnapshot
from maxd.memory.review import (
    REVIEW_COOLDOWN,
    REVIEW_DAILY_LIMIT,
    PolicyResult,
    ReviewDecision,
    decide_review,
    log_over_budget,
    loose_fingerprint,
)
from maxd.memory.review_pass import run_review_pass
from maxd.memory.writer import MemoryWriter
from maxd.model_choice import CLI_DEFAULT, ModelChoice
from maxd.providers.base import Provider
from maxd.store.memory_review_state import MemoryReviewStateStore, ReviewReservation

if TYPE_CHECKING:
    from maxd.store.policy import PolicyStore

_LOG = logging.getLogger(__name__)

#: The pass work, run inside the launcher-owned task.
type ReviewWork = Callable[[], Coroutine[Any, Any, None]]
#: Start ``work`` as a review run; the run id, or ``None`` while a
#: background memory pass is in flight or paused (launcher seam).
type ReviewDispatch = Callable[[ReviewWork], str | None]


def memory_review_policy(policy: "PolicyStore") -> Callable[[], PolicyResult]:
    """The memory policy as the review reads it: anything but Allow
    skips, and an unreadable policy blocks — the review never runs on
    a policy nobody could read, and the failure never propagates into
    the committed write that triggered the check."""

    def read() -> PolicyResult:
        from maxd.store.policy import PolicyCorruptError, effective_result

        try:
            return effective_result("memory", policy.read().choice_for("memory"), "full_auto")
        except PolicyCorruptError:
            return "block"
        except Exception as error:
            _LOG.warning(
                "memory_review_policy_check_failed",
                extra={"error": type(error).__name__},
            )
            return "block"

    return read


@dataclass(frozen=True, slots=True)
class _ReviewInFlight:
    """One dispatched pass: its snapshot, why it started, its count."""

    snapshot: bytes
    reason: str
    reservation: ReviewReservation


def _local_now() -> datetime:
    return datetime.now().astimezone()


class MemoryReview:
    """Starts at most one review pass at a time; see module docstring."""

    def __init__(
        self,
        *,
        data_dir: Path,
        files: MemoryFiles,
        writer: MemoryWriter,
        provider: Provider,
        state: MemoryReviewStateStore,
        policy: Callable[[], PolicyResult],
        dispatch: ReviewDispatch,
        refuse: Callable[[], None],
        choice: Callable[[], ModelChoice] = lambda: CLI_DEFAULT,
        tidy_last_finished: Callable[[], datetime | None] | None = None,
        now: Callable[[], datetime] = _local_now,
        budget_bytes: int = MEMORY_BUDGET_BYTES,
    ) -> None:
        self._data_dir = data_dir
        self._files = files
        self._writer = writer
        self._provider = provider
        self._state = state
        self._policy = policy
        self._dispatch = dispatch
        self._refuse = refuse
        self._choice = choice
        self._tidy_last_finished = tidy_last_finished
        self._now = now
        self._budget = budget_bytes
        self._in_flight: _ReviewInFlight | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._recheck: asyncio.TimerHandle | None = None

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        """Capture the loop committed-write callbacks marshal onto;
        owner saves arrive on worker threads (``to_thread``)."""
        self._loop = loop

    @property
    def in_flight(self) -> bool:
        return self._in_flight is not None

    @property
    def recheck_armed(self) -> bool:
        return self._recheck is not None and not self._recheck.cancelled()

    def changed(self, snapshot: MemorySnapshot | None = None) -> None:
        """A memory write committed (or a recheck came due): evaluate."""
        if self._loop is None:
            # Constructed off the loop (tests): adopt the first loop a
            # committed write arrives on, so later worker-thread owner
            # saves marshal onto it instead of dispatching off-thread.
            with contextlib.suppress(RuntimeError):
                self._loop = asyncio.get_running_loop()
        loop = self._loop
        if loop is not None:
            try:
                running: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
            except RuntimeError:
                running = None
            if running is not loop:
                loop.call_soon_threadsafe(self._changed, snapshot)
                return
        self._changed(snapshot)

    def _changed(self, snapshot: MemorySnapshot | None) -> None:
        if self._in_flight is not None:
            return  # the finish re-evaluates once
        if snapshot is not None:
            data = snapshot.data
        else:
            try:
                data = self._files.snapshot("memory").data
            except OSError:
                _LOG.exception("memory_review_size_check_failed")
                return
        decision = self._decide(data)
        if decision is None:
            return
        if decision.starts:
            self._start()
        else:
            self._skip(decision)

    def _skip(self, decision: ReviewDecision) -> None:
        if decision.kind == "skip_policy":
            _LOG.info("memory_review_skipped_by_policy")
        elif decision.kind == "skip_cooldown" and decision.retry_after is not None:
            self._arm_recheck(decision.retry_after.total_seconds())

    def _decide(self, data: bytes) -> ReviewDecision | None:
        """The pure decision over persisted state; ``None`` when the
        state or snapshot could not be read (next write retries)."""
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            _LOG.warning("memory_review_snapshot_unreadable")
            return None
        tidy_finished = None
        if self._tidy_last_finished is not None:
            try:
                tidy_finished = self._tidy_last_finished()
            except Exception as error:
                _LOG.warning(
                    "memory_review_tidy_finish_check_failed",
                    extra={"error": type(error).__name__},
                )
        try:
            state = self._state.read(self._now(), tidy_last_finished=tidy_finished)
        except Exception as error:
            _LOG.warning("memory_review_state_read_failed", extra={"error": type(error).__name__})
            return None
        return decide_review(
            size_bytes=len(data),
            loose=loose_fingerprint(parse(text).entries),
            reviewed_loose=state.loose_fingerprint,
            in_flight=self._in_flight is not None,
            policy=self._policy(),
            passes_today=state.passes_today,
            last_finished=state.last_finished_at,
            now=self._now(),
            budget_bytes=self._budget,
        )

    def _start(self) -> None:
        try:
            # Refusal before backup and reserve, so a pass refused
            # during shutdown leaves no copy and consumes no count.
            self._refuse()
        except EngineClosing:
            _LOG.info("memory_review_skipped_closing")
            return
        reservation: ReviewReservation | None = None
        try:
            with self._files.locked():
                snapshot = self._files.snapshot("memory")
                read_at = ERASE_GENERATION.current()
                decision = self._decide(snapshot.data)
                if decision is None or not decision.starts:
                    if decision is not None:
                        self._skip(decision)
                    return
                loose = loose_fingerprint(parse(snapshot.data.decode("utf-8")).entries)
                reservation = self._state.reserve(self._now(), loose, REVIEW_DAILY_LIMIT)
                if reservation is None:
                    return  # the cap was taken between decide and reserve
                back_up(self._data_dir / BACKUP_DIR_NAME, "memory", snapshot.data, self._now())
        except Exception:
            if reservation is not None:
                self._release(reservation)
            _LOG.exception("memory_review_start_failed")
            return
        in_flight = _ReviewInFlight(snapshot.data, decision.kind, reservation)
        self._in_flight = in_flight
        text = snapshot.data.decode("utf-8")
        try:
            run_id = self._dispatch(lambda: self._run(in_flight, text, read_at))
        except EngineClosing:
            self._in_flight = None
            self._release(reservation)
            _LOG.info("memory_review_skipped_closing")
            return
        except Exception:
            # The launch may already have committed a run row; the
            # count stands and the finish stamps, anti-loop.
            self._in_flight = None
            self._stamp_finish()
            self._arm_recheck(REVIEW_COOLDOWN.total_seconds())
            _LOG.exception("memory_review_start_failed")
            return
        if run_id is None:
            # A background pass (reflection) holds the shared slot, or
            # stop-all is pausing: this pass provably never started.
            self._in_flight = None
            self._release(reservation)
            _LOG.info("memory_review_dispatch_busy")

    async def _run(self, in_flight: _ReviewInFlight, text: str, read_at: int) -> None:
        failed = False
        try:
            await run_review_pass(
                self._provider,
                self._writer,
                text,
                choice=self._choice(),
                budget_bytes=self._budget,
                read_at=read_at,
            )
        except BaseException:
            failed = True
            raise
        finally:
            self._finished(in_flight, failed=failed)

    def _finished(self, in_flight: _ReviewInFlight, *, failed: bool) -> None:
        if self._in_flight is not in_flight:
            return  # a stale finish must not clear a newer pass
        self._in_flight = None
        self._stamp_finish()
        try:
            data = self._files.snapshot("memory").data
        except OSError:
            _LOG.exception("memory_review_size_check_failed")
            return
        if failed:
            # 2c logged no over-budget line on this path; the finish
            # owns it. A finished pass already logged it in 2c.
            log_over_budget(len(data), self._budget)
        decision = self._decide(data)
        if decision is not None and decision.kind == "skip_cooldown":
            # Still needed once the cooldown ends; recheck then rather
            # than waiting for a memory write that may never come.
            retry = decision.retry_after
            self._arm_recheck(
                retry.total_seconds() if retry is not None else REVIEW_COOLDOWN.total_seconds()
            )

    def _stamp_finish(self) -> None:
        try:
            self._state.finish(self._now())
        except Exception as error:
            _LOG.warning(
                "memory_review_state_finish_failed",
                extra={"error": type(error).__name__},
            )

    def _release(self, reservation: ReviewReservation) -> None:
        try:
            self._state.release(reservation)
        except Exception as error:
            _LOG.warning(
                "memory_review_state_release_failed",
                extra={"error": type(error).__name__},
            )

    def _arm_recheck(self, delay: float) -> None:
        """Re-evaluate once after ``delay``; one timer, earliest wins."""
        if self._recheck is not None and not self._recheck.cancelled():
            return
        loop = self._loop
        if loop is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
        self._recheck = loop.call_later(max(delay, 0.0), self._recheck_due)

    def _recheck_due(self) -> None:
        self._recheck = None
        self._changed(None)


def wire_memory_review(
    writer: MemoryWriter, review: MemoryReview, loop: asyncio.AbstractEventLoop | None = None
) -> None:
    """Connect the trigger to one writer's committed writes.

    Call once per writer instance (chat tools, owner saves); ``loop``
    may be omitted when constructed off the loop, in which case
    :meth:`MemoryReview.changed` adopts the first loop it sees."""
    if loop is not None:
        review.attach(loop)
    writer.on_committed_write(review.changed)


__all__ = [
    "MemoryReview",
    "ReviewDispatch",
    "ReviewWork",
    "memory_review_policy",
    "wire_memory_review",
]
