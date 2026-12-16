"""Live Activity state for one run, derived purely (task 617, scope 1).

Nothing here sends a push: a later slice wires this into the notifier
and the iOS extension. The state is deliberately text-free — a lock
screen is visible to whoever holds the phone, so only the phase, a step
count and the kind of question waiting may ride along; prompt, reply,
tool targets and approval summaries stay in the app. The apps word each
phase from their own catalog (en + tr), like ``payloads.py`` titles.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from maxd.json_types import JsonObject
from maxd.providers.base import ErrorCode

#: What the activity shows: ``starting`` (queued, or running with nothing
#: yet), ``working`` (progress), ``asking`` (a card waits on the owner),
#: then the terminal three, which end the activity.
type LivePhase = Literal["starting", "working", "asking", "done", "failed", "stopped"]
#: Which card waits while the phase is ``asking``.
type AskKind = Literal["approval", "secret"]

#: The attributes type the iOS extension registers; the two must agree.
ATTRIBUTES_TYPE = "MaxRunActivityAttributes"
#: How long an update stays fresh; a quieter run reads as stale instead
#: of claiming to work forever. The engine refreshes well inside it.
STALE_AFTER_SECONDS = 15 * 60
#: How long a finished activity lingers after its end push.
END_DISMISSAL_SECONDS = 15 * 60
#: The fixed words of the alert Apple requires on a push-to-start, as
#: localization keys the phone resolves; never anything of the run.
START_TITLE_KEY = "Max is working"
START_BODY_KEY = "Open Max to see it."

#: Visible progress: text and tool activity only. Usage and vault fills
#: say nothing actionable (a fill must never announce itself). A refused
#: step counts: the run visibly acted and was refused.
_PROGRESS_EVENTS = frozenset(
    {"text_delta", "tool_call", "tool_step", "recovery_step", "step_refused"}
)
_TERMINAL_PHASES = frozenset({"done", "failed", "stopped"})


@dataclass(frozen=True, slots=True)
class LiveActivityState:
    """One run's content state: a phase, never any text.

    ``ask_kind`` is set exactly while ``asking``; the guard keeps a
    hand-built state from claiming (or hiding) a card.
    """

    phase: LivePhase
    #: Tool steps recorded so far; the island's progress count.
    step_count: int = 0
    #: The card waiting on the owner; set only while ``asking``.
    ask_kind: AskKind | None = None

    def __post_init__(self) -> None:
        if (self.phase == "asking") != (self.ask_kind is not None):
            raise ValueError("ask_kind is set exactly while asking")
        if self.step_count < 0:
            raise ValueError("step_count cannot be negative")

    @property
    def is_terminal(self) -> bool:
        """True when this state ends the activity instead of updating it."""
        return self.phase in _TERMINAL_PHASES


def derive_live_activity_state(
    run_status: str,
    event_types: Iterable[str],
    *,
    error_code: ErrorCode | None = None,
) -> LiveActivityState:
    """Derive the state from a run row's status and its event types.

    ``event_types`` are the persisted ``run_events.type`` values in id
    order; only the type is read, never the data, so no text can leak.
    ``error_code`` is the terminal error's code when the caller has it:
    ``interrupted`` is the owner's stop (or a restart), so ``stopped``,
    not ``failed``. An unknown status is a programming error: the closed
    set is queued, running, done, error.

    A terminal status wins over terminal events (the status is the
    single-winner write); events only fill a non-terminal lag. Asks
    resolve by kind, newest of that kind first — an approximation until
    slice 2 passes exact ask ids. Queued with ask/progress events is
    unreachable, so that combination is deliberately unspecified.
    """
    if run_status not in ("queued", "running", "done", "error"):
        raise ValueError(f"unknown run status {run_status!r}")
    steps = 0
    progressed = False
    # Unresolved asks in arrival order; the top is the current card.
    asks: list[AskKind] = []
    last_terminal: Literal["done", "error"] | None = None
    for event_type in event_types:
        if event_type == "tool_step":
            steps += 1
        if event_type in _PROGRESS_EVENTS:
            progressed = True
        elif event_type == "approval_requested":
            asks.append("approval")
        elif event_type == "secret_requested":
            asks.append("secret")
        elif event_type == "approval_resolved":
            _resolve(asks, "approval")
        elif event_type == "secret_resolved":
            _resolve(asks, "secret")
        elif event_type == "done":
            last_terminal = "done"
        elif event_type == "error":
            last_terminal = "error"
    # Terminal beats an open ask: ending expires the card
    # (store/run_terminal.py). The status decides before events.
    if run_status == "done":
        return LiveActivityState("done", steps)
    if run_status == "error" or last_terminal == "error":
        phase: LivePhase = "stopped" if error_code == "interrupted" else "failed"
        return LiveActivityState(phase, steps)
    if last_terminal == "done":
        return LiveActivityState("done", steps)
    if asks:
        return LiveActivityState("asking", steps, asks[-1])
    if run_status == "running" and progressed:
        return LiveActivityState("working", steps)
    return LiveActivityState("starting", steps)


def _resolve(asks: list[AskKind], kind: AskKind) -> None:
    """Drop the newest unresolved ask of ``kind``, if there is one.

    A resolution with no matching request is ignored, not an error.
    """
    for index in range(len(asks) - 1, -1, -1):
        if asks[index] == kind:
            del asks[index]
            return


def content_state(state: LiveActivityState) -> JsonObject:
    """The ActivityKit content state, camelCase as the Swift type reads it.

    ``askKind`` is omitted when nothing waits: an APNs content state
    replaces the whole state, so an absent optional reads as nil.
    """
    content: JsonObject = {"phase": state.phase, "stepCount": state.step_count}
    if state.ask_kind is not None:
        content["askKind"] = state.ask_kind
    return content


def start_payload(
    state: LiveActivityState,
    *,
    run_id: str,
    conversation_id: str,
    timestamp: int,
) -> JsonObject:
    """The push-to-start payload: attributes carry ids only, no text.

    The ids let a tap open the run's chat. Apple requires an alert on a
    start (a person is told of an activity they did not start), so it
    carries fixed localization keys and no sound, like Dot's live start;
    ``input-push-token`` asks iOS to hand the app the activity's own
    update token to upload back.
    """
    aps: JsonObject = {
        "timestamp": timestamp,
        "event": "start",
        "content-state": content_state(state),
        "attributes-type": ATTRIBUTES_TYPE,
        "attributes": {"runID": run_id, "conversationID": conversation_id},
        "input-push-token": 1,
        "alert": {"title-loc-key": START_TITLE_KEY, "body-loc-key": START_BODY_KEY},
        "stale-date": timestamp + STALE_AFTER_SECONDS,
    }
    return {"aps": aps}


def update_payload(
    state: LiveActivityState,
    *,
    timestamp: int,
    dismissal_seconds: int = END_DISMISSAL_SECONDS,
) -> JsonObject:
    """The update or end payload for a state, by whether it is terminal.

    An end carries a dismissal date; an update a stale date, so a run
    the engine stops reporting on stops claiming to work. A superseded
    or gone run ends with ``dismissal_seconds=0``: it leaves the lock
    screen at once instead of lingering like a finished one.
    """
    aps: JsonObject = {
        "timestamp": timestamp,
        "event": "end" if state.is_terminal else "update",
        "content-state": content_state(state),
    }
    if state.is_terminal:
        aps["dismissal-date"] = timestamp + dismissal_seconds
    else:
        aps["stale-date"] = timestamp + STALE_AFTER_SECONDS
    return {"aps": aps}
