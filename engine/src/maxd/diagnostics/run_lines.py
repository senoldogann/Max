"""The run's two typed lines, built from the values the caller has (task 366).

A builder returns the line and the caller writes it, so each call site in
``api/run_stream.py`` is one statement and the shape of a run's lines lives
here, next to the sink they go to.
"""

from datetime import datetime
from time import perf_counter
from typing import assert_never

from maxd.diagnostics.lines import FinalStatus, ProviderCall, RunFinalized
from maxd.providers.base import Done, Error, ErrorCode


def _final_status(code: ErrorCode) -> FinalStatus:
    """The end state of the run a terminal error with ``code`` ended.

    A ``match`` that covers every code: one the engine gains later is a
    basedpyright error here, not a silent ``failed`` in the owner's file.
    """
    match code:
        case "timed_out" | "owner_hold_expired":
            return "timed_out"
        case "interrupted":
            return "cancelled"
        case (
            "auth"
            | "entitlement"
            | "quota"
            | "reset"
            | "transient"
            | "malformed"
            | "unavailable"
            | "too_late"
            | "no_progress"
        ):
            return "failed"
        case _:
            assert_never(code)


def elapsed_ms(started: float) -> float:
    """The milliseconds since ``started``, to three decimals, as a line carries them."""
    return round((perf_counter() - started) * 1000, 3)


def run_end_line(
    run_id: str, event: Done | Error, created_at: str, finished_at: str
) -> RunFinalized:
    """The run's one end line, timed from the two row timestamps.

    Every terminal write in the store calls this: a stopped, timed-out,
    crashed or recovered run has no start time in memory, and the row's own
    ``created_at`` gives all of them the same measure, the one
    :class:`~maxd.diagnostics.lines.RunFinalized` describes.

    Raises ``ValueError`` when the two timestamps give no duration. The store
    writes through :func:`~maxd.diagnostics.current.write_run_end`, which
    keeps that from reaching the run's end.
    """
    return run_finalized(run_id, event, _duration_between(created_at, finished_at))


def _duration_between(created_at: object, finished_at: object) -> float:
    """The two ISO timestamps as milliseconds.

    Raises ``ValueError`` for a timestamp that is not text (a row damaged
    into a BLOB reads back as bytes), one that does not parse, a pair of
    which only one carries a UTC offset, and a pair whose end is before
    its start: none of those gives a duration anyone measured, and the
    file never carries one nobody did.
    """
    if not isinstance(created_at, str) or not isinstance(finished_at, str):
        raise ValueError(f"A run row time is not text: {created_at!r} to {finished_at!r}.")
    started = datetime.fromisoformat(created_at)
    ended = datetime.fromisoformat(finished_at)
    if (started.tzinfo is None) != (ended.tzinfo is None):
        raise ValueError(f"Only one of {created_at!r} and {finished_at!r} carries a UTC offset.")
    if ended < started:
        raise ValueError(f"The run ended at {finished_at!r}, before it started at {created_at!r}.")
    return round((ended - started).total_seconds() * 1000, 3)


def provider_call(
    provider: str,
    run_id: str,
    duration_ms: float,
    code: ErrorCode | None,
    ttft_ms: int | None,
    *,
    model_gap_ms: int | None = None,
    tokens_in: int | None = None,
    tokens_out: int | None = None,
    cache_read: int | None = None,
    cache_creation: int | None = None,
    num_turns: int | None = None,
    prompt_chars: int | None = None,
    history_chars: int | None = None,
    prompt_version: int | None = None,
) -> ProviderCall:
    """The line for one provider stream.

    The stream reports neither an HTTP status nor token counts, so those fields
    stay empty, and the model is ``custom`` because the stream does not name it.
    ``ttft_ms`` is the provider's measured first-token time, when it gave one;
    ``model_gap_ms`` is the stream's last measured model gap.
    ``prompt_chars`` and ``history_chars`` are the sizes of the system prompt and
    history this run sent, tied to ``prompt_version``.
    ``tokens_in`` is fresh input; cache reads and writes stay in their own fields.
    """
    return ProviderCall(
        run_id,
        provider,
        "custom",
        duration_ms,
        None,
        code,
        tokens_in,
        tokens_out,
        ttft_ms=ttft_ms,
        prompt_chars=prompt_chars,
        history_chars=history_chars,
        prompt_version=prompt_version,
        cache_read=cache_read,
        cache_creation=cache_creation,
        num_turns=num_turns,
        model_gap_ms=model_gap_ms,
    )


def run_finalized(run_id: str, event: Done | Error, duration_ms: float) -> RunFinalized:
    """The line for the event that ended the run: finished, failed, cancelled or timed out."""
    if not isinstance(event, Error):
        return RunFinalized(run_id, "finished", duration_ms, None)
    return RunFinalized(run_id, _final_status(event.code), duration_ms, event.code)
