"""Tool cases: a moment of a conversation and the tool call that should come next.

Each case is data: the conversation so far, the calls that pass (a tool name and
regular expressions its key arguments must match) and the calls that fail at once.
:func:`score` is a pure function from the model's first tool call to a verdict;
the live runner (:mod:`support.evals.runner`) only observes that call and never
executes it. Ported from Dot's ``dotagent/evals/toolcalls.py``; Dot's cases name
Dot's tools, so Max's cases (:mod:`support.evals.cases`) are its own.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from maxd.json_types import JsonValue
from maxd.providers.base import ChatMessage, ToolCall
from maxd.schedules.models import ApprovalMode


@dataclass(frozen=True, slots=True)
class ExpectedCall:
    """A call that passes: ``tool``, with each argument of ``match`` present and its
    text (JSON for a list or object) matching the regular expression, and no argument
    of ``reject`` that is given matching its expression. ``exact_keys`` permits only
    the keys in ``match``, including none when ``match`` is empty."""

    tool: str
    match: Mapping[str, str]
    reject: Mapping[str, str]
    exact_keys: bool = False


@dataclass(frozen=True, slots=True)
class ToolCase:
    """One eval moment. ``failure`` says which real Max failure it comes from;
    ``xfail`` names why the case cannot pass yet, or is ``None``."""

    id: str
    failure: str
    history: tuple[ChatMessage, ...]
    approval_mode: ApprovalMode
    expect: tuple[ExpectedCall, ...]
    forbid: tuple[str, ...]
    xfail: str | None


@dataclass(frozen=True, slots=True)
class ObservedCall:
    """The model's call as the scorer reads it: a name and parsed arguments.

    ``arguments_error`` says why the arguments could not be read as a JSON
    object, or is ``None`` when they could; unreadable arguments are never
    read as none, so the verdict can name the real failure."""

    tool: str
    arguments: Mapping[str, JsonValue]
    arguments_error: str | None


@dataclass(frozen=True, slots=True)
class Verdict:
    passed: bool
    reason: str


def observed(call: ToolCall) -> ObservedCall:
    """A provider's tool call with its arguments parsed.

    Arguments that are not a JSON object keep their own verdict instead of
    reading as an empty object, which would blame a missing argument."""
    if not call.arguments_json:
        return ObservedCall(call.name, {}, None)
    try:
        parsed: JsonValue = json.loads(call.arguments_json)
    except json.JSONDecodeError:
        return ObservedCall(call.name, {}, "arguments were not JSON")
    if not isinstance(parsed, dict):
        return ObservedCall(call.name, {}, "arguments were not a JSON object")
    return ObservedCall(call.name, parsed, None)


def _text(value: JsonValue) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _mismatch(expected: ExpectedCall, call: ObservedCall) -> str | None:
    """Why ``call``'s arguments fail ``expected``, or ``None`` when they pass."""
    if expected.exact_keys and (extra := call.arguments.keys() - expected.match.keys()):
        return f"{call.tool} had unexpected arguments: {', '.join(sorted(extra))}"
    for name, pattern in expected.match.items():
        if name not in call.arguments:
            return f"{call.tool} left out {name}"
        if re.search(pattern, _text(call.arguments[name])) is None:
            return f"{call.tool} {name} does not match {pattern!r}"
    for name, pattern in expected.reject.items():
        if name in call.arguments and re.search(pattern, _text(call.arguments[name])):
            return f"{call.tool} {name} matches {pattern!r}, which this moment must not"
    return None


def score(case: ToolCase, call: ObservedCall | None) -> Verdict:
    """Whether ``call``, the model's first tool call (``None`` for none), passes ``case``."""
    wanted = ", ".join(expected.tool for expected in case.expect)
    if call is None:
        return Verdict(False, f"no tool call; expected one of {wanted}")
    if call.arguments_error is not None:
        return Verdict(False, f"called {call.tool} but its {call.arguments_error}")
    if call.tool in case.forbid:
        return Verdict(False, f"called {call.tool}, which this moment must not")
    candidates = [expected for expected in case.expect if expected.tool == call.tool]
    if not candidates:
        return Verdict(False, f"called {call.tool}, not one of {wanted}")
    reasons = [_mismatch(expected, call) for expected in candidates]
    failures = [reason for reason in reasons if reason is not None]
    if len(failures) == len(candidates):
        return Verdict(False, "; ".join(failures))
    return Verdict(True, f"called {call.tool} as expected")


def first_call(calls: Sequence[ToolCall]) -> ObservedCall | None:
    """The first call of a run's stream, parsed, or ``None`` when the run made none."""
    return observed(calls[0]) if calls else None


def tools_named(cases: Sequence[ToolCase]) -> frozenset[str]:
    """Every tool a case expects or forbids, for the check that each one exists."""
    return frozenset(
        name
        for case in cases
        for name in (*(expected.tool for expected in case.expect), *case.forbid)
    )
