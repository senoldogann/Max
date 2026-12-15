"""A progress watchdog for repeats, cycles and failure streaks (task 339).

``observe`` is pure: given the run's earlier tool calls and the call that
just finished, it returns a verdict. A pattern that continues escalates
nudge -> ask -> stop, derived only from the history, so the caller keeps no
escalation state of its own:

- the same call failing three times in a row, or succeeding three times
  with the identical result, nudges; a fourth asks, a fifth stops;
- two distinct calls alternating A-B-A-B, each returning the identical
  result every time, nudge; the fifth call asks, the sixth stops;
- five tool failures in a row nudge, seven ask, nine stop.

A call that breaks the pattern (a different approach, a success, a changed
result while polling or scrolling) clears it: every pattern reads only
the suffix of the history. Scrolling a long page and looking at each new
screen alternates two calls, but the look's result changes every round,
so it is progress, not a cycle.

Results are compared as the tool returned them, so a result that differs on
every call is never the identical result twice. That holds for every result
fenced with a per-call nonce (browser and desktop views, also after a
navigate, a find or an act; calendar_events and reminders_list; goal_list,
goal_create, schedule_list and schedule_create; a memory_recall that finds
something) and for results that count (the file name of a
browser_screenshot, the revision of a memory_append). For those calls the
rules catch a call that keeps failing and a streak of failures; calls that
succeed and change nothing are left to the run's time limit.

A pending result (a ``shell_poll`` of a job that still runs, a
``one_time_code`` before the text arrives) is waiting, not looping: the
tool marks it on its ``ToolResult``, and it never counts toward a repeat or
a cycle, however often it comes back the same. It still breaks a failure
streak like any success. An identical result that is not pending still
counts, so a real loop still stops.
"""

import json
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from maxd.json_types import JsonObject

#: How long a run may produce no output while no tool is working before it
#: fails as silent. Approval waits never count toward it.
SILENCE_LIMIT_SECONDS = 600.0

#: The terminal text of a run the silence watch ended.
SILENCE_MESSAGE = "Stopped: no output and no tool activity for 10 minutes."

type VerdictKind = Literal["ok", "nudge", "ask", "stop"]

_SEVERITY: dict[VerdictKind, int] = {"ok": 0, "nudge": 1, "ask": 2, "stop": 3}


@dataclass(frozen=True, slots=True)
class ObservedCall:
    """One tool call as the watchdog sees it: its name and arguments."""

    name: str
    arguments: JsonObject


@dataclass(frozen=True, slots=True)
class ObservedResult:
    """One tool result as the watchdog sees it."""

    text: str
    is_error: bool
    #: The tool is still waiting on something outside the run; see the module.
    pending: bool = False


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """One finished call, reduced to what the patterns compare.

    The result text itself is not kept (a browser view is large); its
    digest is, so "the identical result again" still compares exactly.
    """

    name: str
    signature: str
    is_error: bool
    result_digest: str
    pending: bool = False


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the watchdog says about the call that just finished.

    ``text`` is appended to the tool result for nudge and ask, and is the
    run's terminal reason for stop. An ok verdict carries no text.
    """

    kind: VerdictKind
    text: str


def history_entry(call: ObservedCall, result: ObservedResult) -> HistoryEntry:
    """Reduce one finished call to its history entry."""
    arguments = json.dumps(call.arguments, sort_keys=True, separators=(",", ":"))
    return HistoryEntry(
        name=call.name,
        signature=f"{call.name}\x00{arguments}",
        is_error=result.is_error,
        result_digest=sha256(result.text.encode("utf-8")).hexdigest(),
        pending=result.pending,
    )


def observe(
    history: tuple[HistoryEntry, ...], call: ObservedCall, result: ObservedResult
) -> Verdict:
    """Judge ``call``/``result`` against the run's earlier ``history``."""
    entries = (*history, history_entry(call, result))
    verdicts = (_repeat(entries), _cycle(entries), _failure_streak(entries))
    return max(verdicts, key=lambda verdict: _SEVERITY[verdict.kind])


def _escalate(level: int, pattern: str) -> Verdict:
    """The verdict for a pattern at escalation ``level`` (1, 2, then 3+)."""
    if level <= 0:
        return Verdict("ok", "")
    if level == 1:
        return Verdict(
            "nudge",
            f"Progress check: {pattern}. Do not repeat the same calls unchanged; "
            "change the approach, or check what is different before trying again.",
        )
    if level == 2:
        return Verdict(
            "ask",
            f"Progress check: {pattern}, still, after the warning. Stop making "
            "tool calls and ask the owner how to proceed, in your reply. Do not "
            "call more tools until the owner answers.",
        )
    return Verdict(
        "stop",
        f"Stopped: {pattern}, after a warning and a request to ask the owner. "
        "The run ends here so it does not loop without progress.",
    )


def _repeat(entries: tuple[HistoryEntry, ...]) -> Verdict:
    """The same call in a row: failing, or succeeding with the same result."""
    last = entries[-1]
    streak = 0
    for entry in reversed(entries):
        if entry.pending:
            break
        if entry.signature != last.signature or entry.is_error != last.is_error:
            break
        if not entry.is_error and entry.result_digest != last.result_digest:
            break
        streak += 1
    if streak < 3:
        return Verdict("ok", "")
    what = "failed" if last.is_error else "returned the identical result"
    return _escalate(streak - 2, f"{last.name} has now {what} {streak} times in a row")


def _cycle(entries: tuple[HistoryEntry, ...]) -> Verdict:
    """Two distinct calls alternating A-B-A-B at the end of the history.

    A round counts only while each call keeps returning the identical
    result: the pair compared is (signature, result digest), so a look
    that shows a new screen breaks the pattern even though the calls
    still alternate.
    """
    if len(entries) < 4:
        return Verdict("ok", "")
    if entries[-2].signature == entries[-1].signature:
        return Verdict("ok", "")
    first = (entries[-2].signature, entries[-2].result_digest)
    second = (entries[-1].signature, entries[-1].result_digest)
    length = 0
    for index in range(len(entries) - 1, -1, -1):
        expected = second if (len(entries) - 1 - index) % 2 == 0 else first
        if entries[index].pending:
            break
        if (entries[index].signature, entries[index].result_digest) != expected:
            break
        length += 1
    if length < 4:
        return Verdict("ok", "")
    if entries[-2].name == entries[-1].name:
        names = f"two {entries[-1].name} calls"
    else:
        names = f"{entries[-2].name} and {entries[-1].name}"
    return _escalate(length - 3, f"the last {length} calls alternate between {names}")


def _failure_streak(entries: tuple[HistoryEntry, ...]) -> Verdict:
    """Consecutive tool failures, whatever the calls were."""
    streak = 0
    for entry in reversed(entries):
        if not entry.is_error:
            break
        streak += 1
    if streak < 5:
        return Verdict("ok", "")
    return _escalate((streak - 5) // 2 + 1, f"the last {streak} tool calls all failed")
