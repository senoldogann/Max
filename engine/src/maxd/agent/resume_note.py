"""What a cut-off run had done, and the note its resume carries (task 333).

Pure functions over the run's persisted events. There are no tool-result
events, so completion is read from the model's own movement: a tool call a
later text delta or tool call follows had returned before the model moved
on (the loop is sequential), and the last tool call with no text after it
is the step the cut-off interrupted — it may or may not have taken effect.
Every outward call therefore carries the same warning in the note, whether
it is listed as completed or as the cut-off step.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from maxd.agent.tool_effect import RISKY_CATEGORIES, ToolEffect, tool_effect
from maxd.providers.base import Error, RunEvent, TextDelta, ToolCall
from maxd.run_error_detail import STOPPED_MESSAGE

#: Error codes that mean the run was cut off, not refused: a restart or a
#: failed start (``interrupted``), a provider failure or crash
#: (``transient``), the watchdog (``timed_out``), an owner hold past its
#: ceiling (``owner_hold_expired``, task 597). Quota, auth, desktop
#: readiness and the like would only repeat their refusal on a resume.
CUT_OFF_CODES: frozenset[str] = frozenset(
    {"interrupted", "transient", "timed_out", "owner_hold_expired"}
)

_ARGUMENT_LIMIT = 300
_PARTIAL_LIMIT = 500


def resumable_error(code: str, message: str) -> bool:
    """Whether a terminal error is a cut-off the owner may resume.

    An owner stop is ``interrupted`` too, but the owner chose it: nothing
    offers or starts a resume for it.
    """
    return code in CUT_OFF_CODES and message != STOPPED_MESSAGE


@dataclass(frozen=True, slots=True)
class ResumeStep:
    """One tool call the cut-off run made."""

    name: str
    effect: ToolEffect
    arguments_json: str | None


@dataclass(frozen=True, slots=True)
class CutOffSummary:
    """The steps of a cut-off run, split by what is known about them."""

    completed: tuple[ResumeStep, ...]
    cut_off: ResumeStep | None
    partial_text: str
    error_code: str | None

    @property
    def steps(self) -> tuple[ResumeStep, ...]:
        return self.completed + ((self.cut_off,) if self.cut_off is not None else ())

    @property
    def outward(self) -> tuple[ResumeStep, ...]:
        return tuple(step for step in self.steps if step.effect == "outward")

    @property
    def has_outward(self) -> bool:
        return bool(self.outward)


def summarize_cut_off(events: Sequence[RunEvent]) -> CutOffSummary:
    """Split a cut-off run's events into completed steps and the cut-off one."""
    calls = [event for event in events if isinstance(event, ToolCall)]
    steps = tuple(
        ResumeStep(call.name, tool_effect(call.name), call.arguments_json) for call in calls
    )
    last_call = max(
        (index for index, event in enumerate(events) if isinstance(event, ToolCall)),
        default=None,
    )
    text_after = (
        "".join(event.text for event in events[last_call + 1 :] if isinstance(event, TextDelta))
        if last_call is not None
        else "".join(event.text for event in events if isinstance(event, TextDelta))
    )
    error = next((event for event in reversed(events) if isinstance(event, Error)), None)
    if steps and not text_after:
        return CutOffSummary(steps[:-1], steps[-1], "", error.code if error else None)
    return CutOffSummary(steps, None, text_after, error.code if error else None)


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _step_line(step: ResumeStep) -> str:
    if step.arguments_json:
        return f"- {step.name} {_cut(step.arguments_json, _ARGUMENT_LIMIT)}"
    return f"- {step.name}"


def resume_note(summary: CutOffSummary) -> str:
    """The system note a resumed run is briefed with."""
    code = f" ({summary.error_code})" if summary.error_code else ""
    lines = [
        "<resume_note>",
        f"The previous run of this task was cut off before it finished{code}. "
        "Continue the same task from where it stopped; do not start over.",
    ]
    if summary.completed:
        names = ", ".join(step.name for step in summary.completed)
        lines.append(
            f"Steps that completed: {names}. "
            "Read-only steps may be repeated if you need their results again."
        )
    if summary.cut_off is not None:
        lines.append(
            f"Cut off during: {summary.cut_off.name}. It may or may not have taken effect."
        )
    elif not summary.completed:
        lines.append("No step had run yet.")
    if summary.outward:
        lines.append(
            "Outward actions that may already have happened — check the current "
            "state before repeating any of them:"
        )
        lines.extend(_step_line(step) for step in summary.outward)
    else:
        lines.append("No outward action was taken in the previous run.")
    if summary.partial_text:
        lines.append(
            "Partial reply already streamed (unfinished, not a final answer): "
            f"{_cut(summary.partial_text, _PARTIAL_LIMIT)!r}"
        )
    lines.append("</resume_note>")
    return "\n".join(lines)


def outward_categories(categories: Iterable[str]) -> bool:
    """Whether any approval category is one that only an outward call carries."""
    return any(category in RISKY_CATEGORIES for category in categories)
