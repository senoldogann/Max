"""Retry the chat queue work that failed on a transient store error."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable

logger = logging.getLogger(__name__)


class ChatAdvances:
    """Runs queue advances for the callers no client retries for.

    A run's done callback, a stop's finalization, ``resume_queue`` and
    the dispatch of an owner message that is already durable each
    own one advance of a conversation; if it fails on a store error
    (``database is locked``, a full disk) and nobody tries again, the next
    queued message waits for an unrelated event. The advance is
    synchronous on the event loop and a claim can already block it for the
    store's busy timeout, so a failure is never retried in place: the next
    attempt is scheduled with ``call_later`` on the bounded ``delays``
    schedule. Each failure logs one ``chat_advance_retry`` warning; when
    the schedule is used up, one ``chat_advance_failed`` error, and the
    message waits for the next message, stop or restart.

    The same schedule retries two neighbours of an advance. Ending a
    claimed run whose start failed (``end_failed_start``): the row stays
    ``running`` with no task behind it until the end write lands, and the
    claim cannot pass it, so a retry that ends it advances the chat,
    unless stop everything has since held the chat back (``cancel``):
    the retry still ends the row, because cancelling it would leave the
    row ``running`` with no task and no way for the next message to
    start anything, but it does not advance the held chat; the owner's
    next message to that chat, sent after stop everything has
    finished, un-holds it (``release``), even one sent while the
    retry is still pending, so the retry that ends the row then
    advances the chat: the advance ends any waiting message stop
    everything held before claiming the owner's new message. A row that
    still cannot be ended is logged once as
    ``chat_failed_start_end_failed`` with its run id. And listing the
    waiting chats in ``resume_queue`` (``resume_failed``): the retry
    re-runs the resume with the chats the first call held back, so a
    chat stop everything could not stop is still not advanced by it.

    At most one retry is pending per conversation, per failed start and
    for the resume; a later advance failure while one is pending leaves
    it in place, and a later resume failure replaces the pending resume
    retry while keeping every chat either failure held back. A retry
    while the launcher is paused starts nothing, because ``advance``
    checks the pause itself; ``cancel`` drops one chat's pending advance
    retry, holds it back from a pending resume and marks its pending
    end retry held (stop everything uses it for a chat whose stop
    failed) and ``close`` cancels every pending retry.

    Only a transient store error is retried: ``sqlite3.OperationalError``
    (locked, busy, disk) and ``OSError``. Any other error is a defect: one
    ``chat_advance_failed`` error names the conversation and the error
    type, then the error is raised to the caller as before, so a done
    callback or a retry timer never leaves it to asyncio's "Exception in
    callback" line, which does not say which chat is stuck.
    """

    def __init__(
        self,
        advance: Callable[[str], None],
        delays: tuple[float, ...],
        end_failed_start: Callable[[str], None],
    ) -> None:
        self._advance = advance
        self._delays = delays
        self._end_failed_start = end_failed_start
        self._pending: dict[str, asyncio.TimerHandle] = {}
        # run id -> (conversation id, timer, advance the chat once ended)
        self._end_pending: dict[str, tuple[str, asyncio.TimerHandle, bool]] = {}
        self._resume_pending: asyncio.TimerHandle | None = None
        self._resume_held: frozenset[str] = frozenset()
        self._resume: Callable[[frozenset[str], int], None] | None = None

    def advance(self, conversation_id: str) -> None:
        """Advance ``conversation_id`` now, scheduling a retry on a store error."""
        if conversation_id not in self._pending:
            self._attempt(conversation_id, 1)

    def advance_failed(
        self, conversation_id: str, error: sqlite3.OperationalError | OSError
    ) -> None:
        """Schedule a retry for an advance the caller already attempted.

        The owner-message dispatch advances directly, so its first
        attempt is not this class's; a transient store error there
        (ending a held waiting message, or the claim) retries on the
        same bounded schedule instead of stranding the durable
        message. A retry already pending for the chat stays: it
        advances the chat when it fires.
        """
        if conversation_id not in self._pending:
            self._failed(conversation_id, 1, error)

    def end_failed_start(self, run_id: str, conversation_id: str) -> None:
        """End a claimed run that never started, retrying a store error.

        The first write happens now, so the common case ends the row
        before the caller moves on. A transient failure schedules the
        write again on the bounded schedule instead of leaving the row
        ``running`` for a restart to recover; while it is pending the
        row is still ``running``, so the claim cannot pass it and the
        chat's waiting messages stay queued behind it.
        """
        _ = self._attempt_end(run_id, conversation_id, 1, True)

    def resume_failed(
        self,
        held: frozenset[str],
        resume: Callable[[frozenset[str], int], None],
        attempt: int,
        error: sqlite3.OperationalError | OSError,
    ) -> None:
        """Schedule ``resume`` again after its waiting-chats read failed.

        The caller still drains the scheduled queue for this attempt;
        only the chat part waits for the retry. A resume that fails
        while an earlier retry is pending replaces it, but a chat either
        failure held back stays held: a later plain resume must not
        un-hold a chat stop everything could not stop.
        """
        if self._resume_pending is not None:
            self._resume_pending.cancel()
            self._resume_pending = None
            held = held | self._resume_held
        fields = {"attempt": attempt, "error_type": type(error).__name__}
        delay = self._delay(attempt)
        if delay is None:
            logger.error("chat_resume_failed", extra=fields, exc_info=error)
            return
        logger.warning("chat_resume_retry", extra=fields)
        self._resume_held = held
        self._resume = resume
        self._resume_pending = asyncio.get_running_loop().call_later(
            delay, self._retry_resume, attempt + 1
        )

    def resume_succeeded(self) -> None:
        """Drop a pending resume retry: a later resume read the waiting chats."""
        if self._resume_pending is not None:
            self._resume_pending.cancel()
            self._resume_pending = None

    def retrying(self) -> frozenset[str]:
        """The conversations with an advance retry scheduled."""
        return frozenset(self._pending)

    def end_retrying(self, run_id: str) -> bool:
        """Whether ``run_id``'s failed start end write is still retrying:
        its row is still ``running``, and the store that refused the end
        write may refuse a claim the same way. Asked by run, not by
        chat: another run's leftover entry, whose row a hand stop has
        since ended, must not stop the advance claiming the next
        waiting message."""
        return run_id in self._end_pending

    def release(self, conversation_id: str) -> None:
        """Un-hold ``conversation_id``: the owner sent it a new message.

        A pending end retry stop everything marked held advances the
        chat again once it ends the row, so a message sent inside the
        retry window runs after that advance ends any waiting message
        stop everything held, instead of sitting behind a retry that
        ends the row and stops. Only an owner action releases (a
        message, or a manual resume, task 333); a scheduled run and
        the queue resume retry never call this.
        """
        for run_id, (chat, handle, _advance) in list(self._end_pending.items()):
            if chat == conversation_id:
                self._end_pending[run_id] = (chat, handle, True)

    def cancel(self, conversation_id: str) -> None:
        """Hold ``conversation_id`` back: its waiting messages start none
        by themselves.

        The pending advance retry is dropped and the chat joins a
        pending resume retry's held set. A pending end retry is kept,
        because it is the only thing that will end its ``running`` row
        short of a hand stop or a restart, but it is marked held so
        ending the row does not advance the chat.
        """
        handle = self._pending.pop(conversation_id, None)
        if handle is not None:
            handle.cancel()
        for run_id, (chat, end_handle, _advance) in list(self._end_pending.items()):
            if chat == conversation_id:
                self._end_pending[run_id] = (chat, end_handle, False)
        if self._resume_pending is not None:
            self._resume_held = self._resume_held | {conversation_id}

    def close(self) -> None:
        """Cancel every pending retry; shutdown starts no new work."""
        for handle in self._pending.values():
            handle.cancel()
        self._pending.clear()
        for _chat, handle, _advance in self._end_pending.values():
            handle.cancel()
        self._end_pending.clear()
        self.resume_succeeded()

    def _delay(self, attempt: int) -> float | None:
        """The wait before the retry of ``attempt``, or None when used up."""
        if attempt > len(self._delays):
            return None
        return self._delays[attempt - 1]

    def _retry(self, conversation_id: str, attempt: int) -> None:
        del self._pending[conversation_id]
        self._attempt(conversation_id, attempt)

    def _attempt(self, conversation_id: str, attempt: int) -> None:
        try:
            self._advance(conversation_id)
        except (sqlite3.OperationalError, OSError) as error:
            self._failed(conversation_id, attempt, error)
        except Exception as error:
            logger.error(
                "chat_advance_failed",
                extra={
                    "conversation_id": conversation_id,
                    "attempt": attempt,
                    "error_type": type(error).__name__,
                },
                exc_info=error,
            )
            raise

    def _failed(
        self, conversation_id: str, attempt: int, error: sqlite3.OperationalError | OSError
    ) -> None:
        fields = {
            "conversation_id": conversation_id,
            "attempt": attempt,
            "error_type": type(error).__name__,
        }
        delay = self._delay(attempt)
        if delay is None:
            logger.error("chat_advance_failed", extra=fields, exc_info=error)
            return
        logger.warning("chat_advance_retry", extra=fields)
        self._pending[conversation_id] = asyncio.get_running_loop().call_later(
            delay, self._retry, conversation_id, attempt + 1
        )

    def _retry_end(self, run_id: str, conversation_id: str, attempt: int) -> None:
        _chat, _handle, advance = self._end_pending.pop(run_id)
        if self._attempt_end(run_id, conversation_id, attempt, advance) and advance:
            # The row is ended (or a stop ended it first) and the chat
            # is not held, so it may advance now: the advance ends any
            # waiting message stop everything held, then claims the
            # owner's new message. A held chat's waiting messages
            # start none by themselves: they wait for the owner's
            # next message, a stop or a restart, and the first two
            # end them instead of starting them.
            self.advance(conversation_id)

    def _attempt_end(self, run_id: str, conversation_id: str, attempt: int, advance: bool) -> bool:
        """Try the end write once; False only while a retry is pending.

        True covers both the write landing and the schedule running
        out: either way no retry is left, and on exhaustion the row
        stays ``running`` for a hand stop of that run or a restart.
        """
        try:
            self._end_failed_start(run_id)
        except (sqlite3.OperationalError, OSError) as error:
            fields = {
                "run_id": run_id,
                "conversation_id": conversation_id,
                "attempt": attempt,
                "error_type": type(error).__name__,
            }
            delay = self._delay(attempt)
            if delay is None:
                logger.error("chat_failed_start_end_failed", extra=fields, exc_info=error)
                return True
            logger.warning("chat_failed_start_end_retry", extra=fields)
            handle = asyncio.get_running_loop().call_later(
                delay, self._retry_end, run_id, conversation_id, attempt + 1
            )
            self._end_pending[run_id] = (conversation_id, handle, advance)
            return False
        return True

    def _retry_resume(self, attempt: int) -> None:
        self._resume_pending = None
        assert self._resume is not None
        self._resume(self._resume_held, attempt)
