"""How long each kind of run may take, and how many scheduled runs may run at once."""

from dataclasses import dataclass

from maxd.store.runs import RunKind

__all__ = [
    "MEMORY_REFLECTION_RUN_LIMIT_SECONDS",
    "MEMORY_REVIEW_RUN_LIMIT_MINUTES",
    "RUN_LIMITS",
    "RunKind",
    "RunLimits",
    "limit_seconds",
    "timed_out_message",
]

CHAT_RUN_LIMIT_MINUTES = 30
"""A chat reply still running after this is stopped as timed out."""

SCHEDULED_RUN_LIMIT_MINUTES = 30
"""A scheduled run still running after this is stopped as timed out."""

TIDY_RUN_LIMIT_MINUTES = 5
"""A memory tidy run still running after this is stopped as timed out."""

TEXT_JOB_RUN_LIMIT_MINUTES = 5
"""A tool-free text job (ideas) still running after this is stopped as timed out."""

OWNER_HOLD_CEILING_MINUTES = 60
"""How long the owner may hold a run's control before it ends (task 597).

The run's own limit pauses while the owner holds it, so without a
ceiling a forgotten hold would keep the run alive for ever. Past the
ceiling the run ends as ``owner_hold_expired``; the resume button
(task 333) makes that recoverable.
"""

MEMORY_REFLECTION_RUN_LIMIT_SECONDS = 120
"""A memory reflection pass still running after this is stopped as timed out."""

MEMORY_REVIEW_RUN_LIMIT_MINUTES = 5
"""A memory review pass still running after this is stopped as timed out.

The review pass shares the reflection pass's single-flight slot; its
kind and limit are admitted ahead of the pass itself.
"""

SCHEDULED_RUN_CONCURRENCY = 2
"""At most this many scheduled runs are in flight at once.

When the Mac wakes, every due slot fires in the same tick; the rest wait in
slot order and start as running ones end. Chat, tidy and text-job runs do not
count toward it and are never held back by it.
"""

ADVANCE_RETRY_SECONDS = (1.0, 5.0, 15.0)
"""Delays before each retry of a chat queue advance that failed on a store error.

The advance runs on the event loop and a claim can already block it for the
store's busy timeout (5 s), so a failed advance is retried later, never in a
loop, and the delays grow past that timeout: the writer holding the lock gets
room to finish and the loop is not stalled back to back.
"""

SCHEDULED_RETRY_SECONDS = 15.0
"""Delay before the one automatic retry of a cut-off scheduled run (task 333)."""

_MINUTES: dict[RunKind, int] = {
    "chat": CHAT_RUN_LIMIT_MINUTES,
    "scheduled": SCHEDULED_RUN_LIMIT_MINUTES,
    "tidy": TIDY_RUN_LIMIT_MINUTES,
    "text_job": TEXT_JOB_RUN_LIMIT_MINUTES,
    "memory_reflection": MEMORY_REFLECTION_RUN_LIMIT_SECONDS // 60,
    "memory_review": MEMORY_REVIEW_RUN_LIMIT_MINUTES,
}

_WHAT: dict[RunKind, str] = {
    "chat": "the reply",
    "scheduled": "the scheduled run",
    "tidy": "the memory tidy run",
    "text_job": "the job",
    "memory_reflection": "the memory reflection pass",
    "memory_review": "the memory review pass",
}


@dataclass(frozen=True, slots=True)
class RunLimits:
    """Wall-clock limits in seconds per run kind and the scheduled concurrency cap.

    ``RUN_LIMITS`` builds it from ``CHAT_RUN_LIMIT_MINUTES`` (30),
    ``SCHEDULED_RUN_LIMIT_MINUTES`` (30), ``TIDY_RUN_LIMIT_MINUTES`` (5),
    ``TEXT_JOB_RUN_LIMIT_MINUTES`` (5), ``MEMORY_REFLECTION_RUN_LIMIT_SECONDS``
    (120), ``SCHEDULED_RUN_CONCURRENCY`` (2) and
    ``ADVANCE_RETRY_SECONDS``, the delays before each retry of a chat queue
    advance that failed on a store error.
    The limit counts from the run's start, approval waits included; a run
    past it is stopped like an owner Stop, ending with one ``timed_out``
    error event. Time the owner holds the run's control does not count
    (task 597); the hold itself is bounded by
    ``OWNER_HOLD_CEILING_MINUTES``. Tests shrink the seconds; the message
    keeps the minutes.
    """

    chat_seconds: float
    scheduled_seconds: float
    tidy_seconds: float
    text_job_seconds: float
    scheduled_concurrency: int
    advance_retry_seconds: tuple[float, ...]
    scheduled_retry_seconds: float = SCHEDULED_RETRY_SECONDS
    memory_reflection_seconds: float = MEMORY_REFLECTION_RUN_LIMIT_SECONDS
    memory_review_seconds: float = MEMORY_REVIEW_RUN_LIMIT_MINUTES * 60


RUN_LIMITS = RunLimits(
    chat_seconds=CHAT_RUN_LIMIT_MINUTES * 60,
    scheduled_seconds=SCHEDULED_RUN_LIMIT_MINUTES * 60,
    tidy_seconds=TIDY_RUN_LIMIT_MINUTES * 60,
    text_job_seconds=TEXT_JOB_RUN_LIMIT_MINUTES * 60,
    scheduled_concurrency=SCHEDULED_RUN_CONCURRENCY,
    advance_retry_seconds=ADVANCE_RETRY_SECONDS,
)


def limit_seconds(limits: RunLimits, kind: RunKind) -> float:
    """The watchdog delay for one run of ``kind``."""
    match kind:
        case "chat":
            return limits.chat_seconds
        case "scheduled":
            return limits.scheduled_seconds
        case "tidy":
            return limits.tidy_seconds
        case "text_job":
            return limits.text_job_seconds
        case "memory_reflection":
            return limits.memory_reflection_seconds
        case "memory_review":
            return limits.memory_review_seconds


def timed_out_message(kind: RunKind) -> str:
    """The terminal ``timed_out`` text for a run of ``kind``."""
    return f"Timed out: {_WHAT[kind]} did not finish within {_MINUTES[kind]} minutes."


def owner_hold_expired_message() -> str:
    """The terminal ``owner_hold_expired`` text (task 597)."""
    return (
        f"The owner held control of this run for {OWNER_HOLD_CEILING_MINUTES} minutes, "
        "so Max ended it. Resume to continue from where it stopped."
    )
