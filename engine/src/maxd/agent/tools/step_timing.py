"""Per-step clocks for desktop actions (task 690): index and milliseconds only."""

from contextvars import ContextVar
from dataclasses import dataclass
from time import perf_counter

from maxd.json_types import JsonObject, JsonValue


@dataclass(frozen=True, slots=True)
class StepTiming:
    """One desktop step's clocks: integers and its index, never text."""

    index: int
    gate_ms: int = 0
    dispatch_ms: int = 0
    settle_ms: int = 0
    model_gap_ms: int | None = None
    ttft_ms: int | None = None

    def to_dict(self) -> JsonObject:
        return {
            "index": self.index,
            "gate_ms": self.gate_ms,
            "dispatch_ms": self.dispatch_ms,
            "settle_ms": self.settle_ms,
            "model_gap_ms": self.model_gap_ms,
            "ttft_ms": self.ttft_ms,
        }


def _ms(data: JsonObject, key: str, *, optional: bool) -> int | None:
    value = data.get(key)
    if optional and value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    raise ValueError(f"step timing field {key!r} must be a non-negative integer")


def timing_from_dict(raw: JsonValue) -> StepTiming:
    """Parse one persisted timing record; malformed fields fail."""
    if not isinstance(raw, dict):
        raise ValueError("step timing must be an object")
    data: JsonObject = {str(key): value for key, value in raw.items()}
    index = _ms(data, "index", optional=False)
    gate = _ms(data, "gate_ms", optional=False)
    dispatch = _ms(data, "dispatch_ms", optional=False)
    settle = _ms(data, "settle_ms", optional=False)
    assert index is not None and gate is not None
    assert dispatch is not None and settle is not None
    return StepTiming(
        index=index,
        gate_ms=gate,
        dispatch_ms=dispatch,
        settle_ms=settle,
        model_gap_ms=_ms(data, "model_gap_ms", optional=True),
        ttft_ms=_ms(data, "ttft_ms", optional=True),
    )


@dataclass(slots=True)
class _StepClock:
    index: int
    gate_ms: int
    settle_ms: int = 0


_ACTIVE: ContextVar[_StepClock | None] = ContextVar("max_step_timing_active", default=None)
_TIMINGS: ContextVar[tuple[StepTiming, ...] | None] = ContextVar(
    "max_step_timing_call", default=None
)


def start_step(index: int, gate_ms: int) -> _StepClock:
    """Begin timing one desktop step: its gate work already measured."""
    clock = _StepClock(index, max(0, gate_ms))
    _ACTIVE.set(clock)
    return clock


def finish_step(clock: _StepClock, started: float) -> StepTiming:
    """End the active step: the settle hook's share is split out of dispatch."""
    total = max(0, round((perf_counter() - started) * 1000))
    settle = min(total, max(0, clock.settle_ms))
    _ACTIVE.set(None)
    return StepTiming(
        index=clock.index,
        gate_ms=clock.gate_ms,
        dispatch_ms=total - settle,
        settle_ms=settle,
    )


def timing_active() -> bool:
    """Whether a desktop step is collecting settle time now."""
    return _ACTIVE.get() is not None


def note_settle_ms(elapsed_ms: float) -> None:
    """Add one settle wait to the active step, when there is one."""
    clock = _ACTIVE.get()
    if clock is not None:
        clock.settle_ms += max(0, round(elapsed_ms))


def publish_call_timings(timings: list[StepTiming]) -> None:
    """Hand this desktop call's step timings to the dispatch that records it."""
    _TIMINGS.set(tuple(timings))


def take_call_timings() -> tuple[StepTiming, ...]:
    """Read and clear the timings of the call that just finished."""
    timings = _TIMINGS.get()
    _TIMINGS.set(None)
    return () if timings is None else timings


def reset_call_timings() -> None:
    """Forget any timings left before this call started."""
    _TIMINGS.set(None)
