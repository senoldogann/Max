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

Browser and desktop views carry a fresh nonce on every render (task 381),
so the digest replaces the nonce in the two view fences
(``web_content``, ``untrusted-desktop``) with a fixed placeholder before
hashing: an unchanged screen is the identical result again, and a changed
screen still differs in its header and body. No other fence is
normalised, so a result that differs on every call for another reason is
still never identical twice. That holds for the other results fenced with
a per-call nonce (``calendar_events`` and ``reminders_list``;
``goal_list``, ``goal_create``, ``schedule_list`` and ``schedule_create``;
a ``memory_recall`` that finds something) and for results that count (the
file name of a ``browser_screenshot``, the revision of a
``memory_append``). For those calls the rules catch a call that keeps
failing and a streak of failures; calls that succeed and change nothing
are left to the run's time limit.

A call that only reads a surface is a pure observation; a call that
changes something is an action. The observations are ``browser_look``,
``browser_find``, ``browser_links``, ``browser_extract``,
``browser_console``, ``browser_network``, ``browser_wait_text``,
``desktop_look``, ``desktop_search`` and a ``browser_act`` whose steps
are all ``wait_for``. They escalate more slowly when they succeed with
the identical result, because polling an unchanged screen is also how a
run waits for a slow page: the sixth identical observation nudges, the
tenth spanning five minutes asks, the fourteenth spanning ten minutes
stops, and an alternating pair of
observation calls takes twice those counts over the same spans. Failing
observations and every action call keep the counts above, so a
scroll-and-look loop at the end of a page still stops at the sixth call.

While the owner holds control of the run's live view, browser and desktop
calls are parked: they neither escalate nor extend a pattern, because
polling a look or retrying a refused act is then the waiting the refusal
text asked for. Other tools judged during a handoff still count, and the
run's time limit still bounds a parked run.

A pending result (a ``shell_poll`` of a job that still runs, a
``one_time_code`` before the text arrives) is waiting, not looping: the
tool marks it on its ``ToolResult``, and it never counts toward a repeat or
a cycle, however often it comes back the same. It still breaks a failure
streak like any success. An identical result that is not pending still
counts, so a real loop still stops.
"""

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Literal

from maxd.json_types import JsonObject

#: How long a run may produce no output while no tool is working before it
#: fails as silent. Approval waits never count toward it.
SILENCE_LIMIT_SECONDS = 600.0

#: The terminal text of a run the silence watch ended.
SILENCE_MESSAGE = "Stopped: no output and no tool activity for 10 minutes."

#: Identical successful observations in a row that nudge, then ask, then
#: stop (task 381). Ask and stop also need the pattern to span the seconds
#: beside them, so a fast poller of a slow page is not stopped inside a
#: minute and three spaced checks over ten minutes are not stopped at all.
#: The stop span is the 600 s bound the silence watch, the approval
#: timeout and the handoff keep already use.
OBSERVATION_REPEAT_NUDGE_CALLS = 6
OBSERVATION_REPEAT_ASK_CALLS = 10
OBSERVATION_REPEAT_ASK_SPAN_SECONDS = 300.0
OBSERVATION_REPEAT_STOP_CALLS = 14
OBSERVATION_REPEAT_STOP_SPAN_SECONDS = 600.0

#: The same table for two observation calls alternating: twice the counts
#: (each round is two calls), the same spans.
OBSERVATION_CYCLE_NUDGE_CALLS = 12
OBSERVATION_CYCLE_ASK_CALLS = 20
OBSERVATION_CYCLE_ASK_SPAN_SECONDS = 300.0
OBSERVATION_CYCLE_STOP_CALLS = 28
OBSERVATION_CYCLE_STOP_SPAN_SECONDS = 600.0

type VerdictKind = Literal["ok", "nudge", "ask", "stop"]

_SEVERITY: dict[VerdictKind, int] = {"ok": 0, "nudge": 1, "ask": 2, "stop": 3}

#: The view fences whose per-render nonce the digest ignores (task 381).
#: Anchored to the two tag names, so page text that merely contains a
#: ``nonce="..."`` is hashed as it arrived.
_VIEW_NONCE: re.Pattern[str] = re.compile(
    r'<(/?)(web_content|untrusted-desktop) nonce="[0-9a-f]{16}"'
)

#: Calls that only read a surface; a wait-only ``browser_act`` joins them.
#: A tool that changes something is an action and stays out (task 381).
_OBSERVATION_TOOLS = frozenset(
    {
        "browser_look",
        "browser_find",
        "browser_links",
        "browser_extract",
        "browser_console",
        "browser_network",
        "browser_wait_text",
        "desktop_look",
        "desktop_search",
    }
)

#: Tool name prefixes parked while the owner holds the live view.
_SURFACE_PREFIXES = ("browser_", "desktop_")


@dataclass(frozen=True, slots=True)
class ObservedCall:
    """One tool call as the watchdog sees it: its name and arguments."""

    name: str
    arguments: JsonObject


@dataclass(frozen=True, slots=True)
class ObservedResult:
    """One tool result as the watchdog sees it.

    ``observed_at`` is monotonic seconds when the result was judged, an
    input rather than a clock read so ``observe`` stays pure.
    ``owner_holds`` says the owner held the run's live view at that moment.
    """

    text: str
    is_error: bool
    observed_at: float
    owner_holds: bool
    #: The tool is still waiting on something outside the run; see the module.
    pending: bool = False


@dataclass(frozen=True, slots=True)
class HistoryEntry:
    """One finished call, reduced to what the patterns compare.

    The result text itself is not kept (a browser view is large); its
    digest is, so "the identical result again" still compares exactly.
    ``observation`` marks a pure reading call and ``parked`` a surface
    call judged while the owner held the live view.
    """

    name: str
    signature: str
    is_error: bool
    result_digest: str
    observed_at: float
    observation: bool
    parked: bool
    pending: bool = False


@dataclass(frozen=True, slots=True)
class Verdict:
    """What the watchdog says about the call that just finished.

    ``text`` is appended to the tool result for nudge and ask, and is the
    run's terminal reason for stop. An ok verdict carries no text.
    """

    kind: VerdictKind
    text: str


def _is_observation(call: ObservedCall) -> bool:
    """Whether ``call`` only reads a surface (or only waits on one)."""
    if call.name in _OBSERVATION_TOOLS:
        return True
    if call.name != "browser_act":
        return False
    steps = call.arguments.get("steps")
    return (
        isinstance(steps, list)
        and bool(steps)
        and all(isinstance(step, dict) and step.get("action") == "wait_for" for step in steps)
    )


def history_entry(call: ObservedCall, result: ObservedResult) -> HistoryEntry:
    """Reduce one finished call to its history entry."""
    arguments = json.dumps(call.arguments, sort_keys=True, separators=(",", ":"))
    digest_text = _VIEW_NONCE.sub(r'<\1\2 nonce=""', result.text)
    return HistoryEntry(
        name=call.name,
        signature=f"{call.name}\x00{arguments}",
        is_error=result.is_error,
        result_digest=sha256(digest_text.encode("utf-8")).hexdigest(),
        observed_at=result.observed_at,
        observation=_is_observation(call),
        parked=result.owner_holds and call.name.startswith(_SURFACE_PREFIXES),
        pending=result.pending,
    )


def observe(
    history: tuple[HistoryEntry, ...], call: ObservedCall, result: ObservedResult
) -> Verdict:
    """Judge ``call``/``result`` against the run's earlier ``history``."""
    entries = (*history, history_entry(call, result))
    if entries[-1].parked:
        return Verdict("ok", "")
    verdicts = (_repeat(entries), _cycle(entries), _failure_streak(entries))
    return max(verdicts, key=lambda verdict: _SEVERITY[verdict.kind])


def _escalate(level: int, pattern: str, observation: bool) -> Verdict:
    """The verdict for a pattern at escalation ``level`` (1, 2, then 3+).

    An observation pattern's nudge names the waiting primitives, because
    "change the approach" is the wrong advice for a run that is waiting;
    by the ask the advice is the same for every pattern.
    """
    if level <= 0:
        return Verdict("ok", "")
    if level == 1 and observation:
        return Verdict(
            "nudge",
            f"Progress check: {pattern}. The screen is not changing. If you are "
            "waiting for something on the page, wait for its text with a wait_for "
            "step or call browser_check for a human check instead of looking "
            "again; if the owner has to act, ask the owner. Do not keep polling "
            "an unchanged screen.",
        )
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


def _observation_level(
    count: int,
    span: float,
    nudge_calls: int,
    ask_calls: int,
    ask_span: float,
    stop_calls: int,
    stop_span: float,
) -> int:
    """Escalation level of an observation pattern of ``count`` over ``span``."""
    if count >= stop_calls and span >= stop_span:
        return 3
    if count >= ask_calls and span >= ask_span:
        return 2
    if count >= nudge_calls:
        return 1
    return 0


def _repeat(entries: tuple[HistoryEntry, ...]) -> Verdict:
    """The same call in a row: failing, or succeeding with the same result."""
    last = entries[-1]
    streak = 0
    first_at = last.observed_at
    for entry in reversed(entries):
        if entry.parked or entry.pending:
            break
        if entry.signature != last.signature or entry.is_error != last.is_error:
            break
        if not entry.is_error and entry.result_digest != last.result_digest:
            break
        streak += 1
        first_at = entry.observed_at
    what = "failed" if last.is_error else "returned the identical result"
    pattern = f"{last.name} has now {what} {streak} times in a row"
    if last.observation and not last.is_error:
        level = _observation_level(
            streak,
            last.observed_at - first_at,
            OBSERVATION_REPEAT_NUDGE_CALLS,
            OBSERVATION_REPEAT_ASK_CALLS,
            OBSERVATION_REPEAT_ASK_SPAN_SECONDS,
            OBSERVATION_REPEAT_STOP_CALLS,
            OBSERVATION_REPEAT_STOP_SPAN_SECONDS,
        )
        return _escalate(level, pattern, observation=True)
    if streak < 3:
        return Verdict("ok", "")
    return _escalate(streak - 2, pattern, observation=False)


def _cycle(entries: tuple[HistoryEntry, ...]) -> Verdict:
    """Two distinct calls alternating A-B-A-B at the end of the history.

    A round counts only while each call keeps returning the identical
    result: the pair compared is (signature, result digest), so a look
    that shows a new screen breaks the pattern even though the calls
    still alternate. A parked entry breaks it too.
    """
    if len(entries) < 4:
        return Verdict("ok", "")
    if entries[-2].signature == entries[-1].signature:
        return Verdict("ok", "")
    first = (entries[-2].signature, entries[-2].result_digest)
    second = (entries[-1].signature, entries[-1].result_digest)
    length = 0
    first_at = entries[-1].observed_at
    for index in range(len(entries) - 1, -1, -1):
        entry = entries[index]
        expected = second if (len(entries) - 1 - index) % 2 == 0 else first
        if entry.parked or entry.pending:
            break
        if (entry.signature, entry.result_digest) != expected:
            break
        length += 1
        first_at = entry.observed_at
    if entries[-2].name == entries[-1].name:
        names = f"two {entries[-1].name} calls"
    else:
        names = f"{entries[-2].name} and {entries[-1].name}"
    pattern = f"the last {length} calls alternate between {names}"
    observation = (
        entries[-2].observation
        and entries[-1].observation
        and not entries[-2].is_error
        and not entries[-1].is_error
    )
    if observation:
        level = _observation_level(
            length,
            entries[-1].observed_at - first_at,
            OBSERVATION_CYCLE_NUDGE_CALLS,
            OBSERVATION_CYCLE_ASK_CALLS,
            OBSERVATION_CYCLE_ASK_SPAN_SECONDS,
            OBSERVATION_CYCLE_STOP_CALLS,
            OBSERVATION_CYCLE_STOP_SPAN_SECONDS,
        )
        return _escalate(level, pattern, observation=True)
    if length < 4:
        return Verdict("ok", "")
    return _escalate(length - 3, pattern, observation=False)


def _failure_streak(entries: tuple[HistoryEntry, ...]) -> Verdict:
    """Consecutive tool failures, whatever the calls were."""
    streak = 0
    for entry in reversed(entries):
        if entry.parked or not entry.is_error:
            break
        streak += 1
    if streak < 5:
        return Verdict("ok", "")
    return _escalate((streak - 5) // 2 + 1, f"the last {streak} tool calls all failed", False)
