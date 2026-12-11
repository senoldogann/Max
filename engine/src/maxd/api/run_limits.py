"""How long each kind of run may take, and how many scheduled runs may run at once."""

from dataclasses import dataclass
from typing import Literal

type RunKind = Literal["chat", "scheduled", "tidy", "text_job"]

CHAT_RUN_LIMIT_MINUTES = 30
"""A chat reply still running after this is stopped as timed out."""

SCHEDULED_RUN_LIMIT_MINUTES = 30
"""A scheduled run still running after this is stopped as timed out."""

TIDY_RUN_LIMIT_MINUTES = 5
"""A memory tidy run still running after this is stopped as timed out."""

TEXT_JOB_RUN_LIMIT_MINUTES = 5
"""A tool-free text job (ideas) still running after this is stopped as timed out."""

SCHEDULED_RUN_CONCURRENCY = 2
"""At most this many scheduled runs are in flight at once.

When the Mac wakes, every due slot fires in the same tick; the rest wait in
slot order and start as running ones end. Chat, tidy and text-job runs do not
count toward it and are never held back by it.
"""

_MINUTES: dict[RunKind, int] = {
    "chat": CHAT_RUN_LIMIT_MINUTES,
    "scheduled": SCHEDULED_RUN_LIMIT_MINUTES,
    "tidy": TIDY_RUN_LIMIT_MINUTES,
    "text_job": TEXT_JOB_RUN_LIMIT_MINUTES,
}

_WHAT: dict[RunKind, str] = {
    "chat": "the reply",
    "scheduled": "the scheduled run",
    "tidy": "the memory tidy run",
    "text_job": "the job",
}


@dataclass(frozen=True, slots=True)
class RunLimits:
    """Wall-clock limits in seconds per run kind and the scheduled concurrency cap.

    ``RUN_LIMITS`` builds it from ``CHAT_RUN_LIMIT_MINUTES`` (30),
    ``SCHEDULED_RUN_LIMIT_MINUTES`` (30), ``TIDY_RUN_LIMIT_MINUTES`` (5),
    ``TEXT_JOB_RUN_LIMIT_MINUTES`` (5) and ``SCHEDULED_RUN_CONCURRENCY`` (2).
    The limit counts from the run's start, approval waits included; a run
    past it is stopped like an owner Stop, ending with one ``timed_out``
    error event. Tests shrink the seconds; the message keeps the minutes.
    """

    chat_seconds: float
    scheduled_seconds: float
    tidy_seconds: float
    text_job_seconds: float
    scheduled_concurrency: int


RUN_LIMITS = RunLimits(
    chat_seconds=CHAT_RUN_LIMIT_MINUTES * 60,
    scheduled_seconds=SCHEDULED_RUN_LIMIT_MINUTES * 60,
    tidy_seconds=TIDY_RUN_LIMIT_MINUTES * 60,
    text_job_seconds=TEXT_JOB_RUN_LIMIT_MINUTES * 60,
    scheduled_concurrency=SCHEDULED_RUN_CONCURRENCY,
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


def timed_out_message(kind: RunKind) -> str:
    """The terminal ``timed_out`` text for a run of ``kind``."""
    return f"Timed out: {_WHAT[kind]} did not finish within {_MINUTES[kind]} minutes."
