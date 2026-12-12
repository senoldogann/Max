"""Retry a chat queue advance that failed on a transient store error."""

import asyncio
import logging
import sqlite3
from collections.abc import Callable

logger = logging.getLogger(__name__)


class ChatAdvances:
    """Runs queue advances for the callers no client retries for.

    A run's done callback, a stop's finalization and ``resume_queue`` each
    own one advance of a conversation; if its claim fails on a store error
    (``database is locked``, a full disk) and nobody tries again, the next
    queued message waits for an unrelated event. The advance is
    synchronous on the event loop and a claim can already block it for the
    store's busy timeout, so a failure is never retried in place: the next
    attempt is scheduled with ``call_later`` on the bounded ``delays``
    schedule. Each failure logs one ``chat_advance_retry`` warning; when
    the schedule is used up, one ``chat_advance_failed`` error, and the
    message waits for the next message, stop or restart.

    At most one retry is pending per conversation; a later failure while
    one is pending leaves it in place. A retry while the launcher is
    paused starts nothing, because ``advance`` checks the pause itself;
    ``cancel`` drops one chat's pending retry (stop everything uses it for
    a chat whose stop failed) and ``close`` cancels every pending retry.

    Only a transient store error is retried: ``sqlite3.OperationalError``
    (locked, busy, disk) and ``OSError``. Any other error is a defect: one
    ``chat_advance_failed`` error names the conversation and the error
    type, then the error is raised to the caller as before, so a done
    callback or a retry timer never leaves it to asyncio's "Exception in
    callback" line, which does not say which chat is stuck.
    """

    def __init__(self, advance: Callable[[str], None], delays: tuple[float, ...]) -> None:
        self._advance = advance
        self._delays = delays
        self._pending: dict[str, asyncio.TimerHandle] = {}

    def advance(self, conversation_id: str) -> None:
        """Advance ``conversation_id`` now, scheduling a retry on a store error."""
        if conversation_id not in self._pending:
            self._attempt(conversation_id, 1)

    def retrying(self) -> frozenset[str]:
        """The conversations with a retry scheduled."""
        return frozenset(self._pending)

    def cancel(self, conversation_id: str) -> None:
        """Drop the pending retry of ``conversation_id``, if there is one."""
        handle = self._pending.pop(conversation_id, None)
        if handle is not None:
            handle.cancel()

    def close(self) -> None:
        """Cancel every pending retry; shutdown starts no new work."""
        for handle in self._pending.values():
            handle.cancel()
        self._pending.clear()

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
        if attempt > len(self._delays):
            logger.error("chat_advance_failed", extra=fields, exc_info=error)
            return
        logger.warning("chat_advance_retry", extra=fields)
        self._pending[conversation_id] = asyncio.get_running_loop().call_later(
            self._delays[attempt - 1], self._retry, conversation_id, attempt + 1
        )
