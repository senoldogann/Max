"""The run's two typed lines, built from the values the caller has (task 366).

A builder returns the line and the caller writes it, so each call site in
``api/run_execute.py`` is one statement and the shape of a run's lines lives
here, next to the sink they go to.
"""

from time import perf_counter

from maxd.diagnostics.lines import FinalStatus, ProviderCall, RunFinalized
from maxd.providers.base import Done, Error, ErrorCode

#: A run's end state from the event that ended it; anything else is a failure.
_FINAL_STATUS: dict[ErrorCode, FinalStatus] = {"timed_out": "timed_out", "interrupted": "cancelled"}


def elapsed_ms(started: float) -> float:
    """The milliseconds since ``started``, to three decimals, as a line carries them."""
    return round((perf_counter() - started) * 1000, 3)


def provider_call(
    provider: str, run_id: str, duration_ms: float, code: ErrorCode | None
) -> ProviderCall:
    """The line for one provider stream.

    The stream reports neither an HTTP status nor token counts, so those fields
    stay empty, and the model is ``custom`` because the stream does not name it.
    """
    return ProviderCall(run_id, provider, "custom", duration_ms, None, code, None, None)


def run_finalized(run_id: str, event: Done | Error, duration_ms: float) -> RunFinalized:
    """The line for the event that ended the run: finished, failed, cancelled or timed out."""
    if not isinstance(event, Error):
        return RunFinalized(run_id, "finished", duration_ms, None)
    return RunFinalized(run_id, _FINAL_STATUS.get(event.code, "failed"), duration_ms, event.code)
