"""Authorization data fixed when a run starts."""

from dataclasses import dataclass, field
from threading import Lock

from maxd.agent.progress import (
    HistoryEntry,
    ObservedCall,
    ObservedResult,
    Verdict,
    history_entry,
    observe,
)
from maxd.rich_items import MessageItem
from maxd.schedules.models import ApprovalMode

#: How many finished calls the progress watchdog remembers. Every pattern
#: it judges is a suffix far shorter than this; the cap only bounds memory.
_HISTORY_LIMIT = 64


@dataclass
class RunActivity:
    """What a run has done so far, shared by every tool call it makes.

    The facts here need a lock: the cards a typed tool presented (written
    once, at the end of the run, with the reply), how many tool calls are
    running at this moment, and the finished calls the progress watchdog
    judges. MCP calls for one run arrive on separate requests, so "another
    tool call is in flight" is a count, not a flag. Counting is what the
    drawn-too-early rule reads: a card presented in the same model step as
    another tool call is refused, because its results are not back yet.
    """

    presented: list[MessageItem] = field(default_factory=list)
    _in_flight: int = 0
    _history: list[HistoryEntry] = field(default_factory=list)
    _stop_reason: str | None = None
    _turn_ended: bool = False
    _lock: Lock = field(default_factory=Lock)

    def begin(self) -> bool:
        """Count one tool call and report whether another was already running."""
        with self._lock:
            self._in_flight += 1
            return self._in_flight > 1

    def end(self) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)

    def tool_working(self) -> bool:
        """Whether any tool call is running right now (the silence watch)."""
        with self._lock:
            return self._in_flight > 0

    def add(self, item: MessageItem) -> None:
        with self._lock:
            self.presented.append(item)

    def items(self) -> tuple[MessageItem, ...]:
        with self._lock:
            return tuple(self.presented)

    def observe(self, call: ObservedCall, result: ObservedResult) -> Verdict:
        """Judge one finished call and record it, atomically.

        Parallel calls finish in completion order; judging and recording
        under one lock keeps the history the order the verdicts saw. A stop
        verdict sticks: ``stop_reason`` then ends the run and refuses every
        later tool call.
        """
        with self._lock:
            verdict = observe(tuple(self._history), call, result)
            self._history.append(history_entry(call, result))
            del self._history[:-_HISTORY_LIMIT]
            if verdict.kind == "stop" and self._stop_reason is None:
                self._stop_reason = verdict.text
            return verdict

    def stop_reason(self) -> str | None:
        """Why the progress watchdog stopped this run, once it has."""
        with self._lock:
            return self._stop_reason

    def end_turn(self) -> None:
        """Mark the reply finished, so the run stops reading the provider stream.

        ``ask_owner`` sets it: a question followed by prose buries the choices.
        The engine stops here, never the model.
        """
        with self._lock:
            self._turn_ended = True

    def turn_ended(self) -> bool:
        with self._lock:
            return self._turn_ended


@dataclass(frozen=True, slots=True)
class RunContext:
    run_id: str
    approval_mode: ApprovalMode
    schedule_id: str | None
    #: The chat the run runs in, so schedule_create knows its calling
    #: chat and can home a one-off there (task 566).
    conversation_id: str
    #: The run's ledger (cards presented, calls in flight, watchdog history).
    #: It is state, not identity, so two contexts for the same run compare
    #: equal.
    activity: RunActivity = field(default_factory=RunActivity, compare=False)
