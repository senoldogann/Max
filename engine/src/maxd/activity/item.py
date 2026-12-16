"""The activity row model: what one timeline row carries and its closed sets.

The derivation lives in ``maxd.activity.feed``; this module holds only the
types the API and the store share with it.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from maxd.activity.actions import ActivityActionKind
from maxd.engine_message_copy import EngineMessageKind
from maxd.step_refused import StepRefusal, refusal_from_dict
from maxd.store.conversations import EngineTitleKind

if TYPE_CHECKING:
    from maxd.store.runs import RunEvent

ActivityKind = Literal["chat", "scheduled", "interrupted", "failed"]
ActivityIcon = Literal["chat", "clock", "alert"]

#: What a row's title is: the run's prompt, or one of the engine's own
#: fallbacks when no prompt is left. The apps format the fallbacks from
#: their catalog, so a Turkish screen never shows the English text in
#: ``title``; ``title`` keeps that English text for older clients.
ActivityTitleKind = Literal["prompt", "scheduled", "chat", "restarted", "memory_tidy"]

#: What state a row is in: waiting for the owner's decision, running
#: while the run is still in flight, or the run's outcome once it ends.
#: The apps use it to tell a waiting row from a finished one of the same
#: kind, and to show in-progress work instead of hiding it.
ActivityState = Literal["waiting", "running", "finished", "failed", "interrupted"]

ICONS: dict[ActivityKind, ActivityIcon] = {
    "chat": "chat",
    "scheduled": "clock",
    "interrupted": "alert",
    "failed": "alert",
}


@dataclass(frozen=True, slots=True)
class ActivityItem:
    """One timeline row: what Max did in one run, or is doing in one still in flight.

    ``approval_id`` names the approval a waiting or running run asked for
    and has not had answered, so the apps can open it; every other row
    carries ``None``.

    ``state`` says what the row is, so the apps can tell a waiting row
    from a finished one of the same kind, and a running row from either.
    ``resets_at`` is the epoch second a used-up usage window resets, when
    the run failed on a ``quota`` error and the provider said so; every
    other row carries ``None``. ``approval_summary`` carries the raw
    approval summary without the English prefix in ``detail``, so the
    apps can format their own localized prefix around it; every other row
    carries ``None``. ``detail`` keeps the English sentence for older
    clients.

    ``title_kind`` says what ``title`` is: the run's prompt, or one of
    the engine's own fallbacks (``scheduled`` and ``chat`` when no prompt is
    left, ``restarted`` when a restart cut the run short, ``memory_tidy``
    for the memory tidy run). The apps format the fallbacks from their
    catalog and show a ``prompt`` title as it arrived.

    ``actions`` says what Max did, one kind per kind of tool the run used,
    in the order it used them. It is empty for a row that is not a finished
    run (waiting, failed, interrupted): those rows already say what
    happened. The apps localize the kinds; ``detail`` keeps the raw tool ids
    for older clients.

    ``conversation_title`` is the side chat's own title, for the row's
    second line and as the title when the run's message has no text;
    ``is_main_chat`` says the run belongs to the owner's main chat, so the
    apps can name that instead. Older clients ignore both.

    ``subagents`` counts the sub-agents the run started (task 547); what
    they did shows in ``actions`` like the main agent's own tools.

    ``refusal`` is the last step the engine refused before any card in
    this run (task 387), or ``None`` when no step was refused that way;
    the apps word it from its reason and title key. Additive.
    """

    id: str
    conversation_id: str
    kind: ActivityKind
    title: str
    title_kind: ActivityTitleKind
    detail: str
    icon: ActivityIcon
    time: str
    approval_id: str | None
    state: ActivityState
    approval_summary: str | None
    error_code: str | None
    resets_at: int | None
    engine_title_kind: EngineTitleKind | None
    actions: tuple[ActivityActionKind, ...]
    conversation_title: str | None
    is_main_chat: bool
    subagents: int = 0
    #: The run was cut off and the owner may resume it (task 333).
    can_resume: bool = False
    refusal: StepRefusal | None = None
    #: The stored one-line outcome and narrative (task 539); ``None``
    #: for a run still in flight or ended before they were recorded.
    outcome: str | None = None
    narrative: str | None = None
    #: What ``outcome`` is when the engine wrote it itself (task 684):
    #: the ideas run's fixed reply, so the apps localize the row's
    #: second line instead of showing the stored English. ``None``
    #: for model text and from an older derivation.
    outcome_kind: EngineMessageKind | None = None


def refusal_of(events: Iterable["RunEvent"]) -> StepRefusal | None:
    """The last step refused before any card in a run, if any (task 387);
    a malformed stored event reads as no refusal, never a failed feed."""
    refusal: StepRefusal | None = None
    for event in events:
        if event.type == "step_refused":
            try:
                refusal = refusal_from_dict(event.data)
            except ValueError:
                refusal = None
    return refusal


def run_error(events: Iterable["RunEvent"]) -> tuple[str | None, str | None, int | None]:
    """The run's terminal error code, message and quota reset, if it recorded one."""
    code: str | None = None
    message: str | None = None
    resets_at: int | None = None
    for event in events:
        if event.type != "error":
            continue
        raw_code = event.data.get("code")
        raw_message = event.data.get("message")
        raw_resets = event.data.get("resets_at")
        code = raw_code if isinstance(raw_code, str) else None
        message = raw_message if isinstance(raw_message, str) else None
        resets_at = (
            raw_resets if isinstance(raw_resets, int) and not isinstance(raw_resets, bool) else None
        )
    return code, message, resets_at
