"""Which Live Activity push, if any, one device gets next (task 617).

Pure and dormant: the slice-2 wiring keeps one ``SentActivity`` per
device — the newest owner/schedule run owns the island, older runs
never take it back — and asks here what to send. A decision is a plan,
not a record: wiring records ``SentActivity`` only on ``sent``, so a
``failed`` push plans again next observation and a ``failed`` end keeps
its row for a later retry. ``delete_row`` on ``end`` means delete after
``sent``/``unregistered``; on ``forget`` delete at once (no push).
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from typing import Literal

from maxd.notify.live_activity import END_DISMISSAL_SECONDS, LiveActivityState

#: Run origin, as ``store.runs.RunKind`` names it; hooks spawn as
#: ``scheduled``. Private tidy/text jobs and memory passes never reach the
#: lock screen: only chat and scheduled runs are ever eligible.
type RunOrigin = Literal[
    "chat", "scheduled", "tidy", "text_job", "memory_reflection", "memory_review"
]
#: What the wiring should do for one device.
type ActivityAction = Literal["start", "update", "end", "forget"]

#: Step-count-only updates go out at most this often per activity.
PROGRESS_MIN_INTERVAL_SECONDS = 30
#: Resend an unchanged state after this long, inside the stale date.
REFRESH_AFTER_SECONDS = 10 * 60


@dataclass(frozen=True, slots=True)
class ActivityCandidate:
    """One spawned run that might own a device's activity.

    ``sequence`` is spawn order (``created_at`` + id after a restart);
    the highest eligible sequence wins, terminal or not.
    """

    run_id: str
    conversation_id: str
    sequence: int
    origin: RunOrigin
    owner_visible: bool
    state: LiveActivityState


@dataclass(frozen=True, slots=True)
class SentActivity:
    """The last state one device accepted for its current activity."""

    run_id: str
    state: LiveActivityState
    #: Epoch seconds of that accepted push; the throttle reads this.
    sent_at: int
    #: The end push was accepted; only the row deletion remains.
    ended: bool = False


@dataclass(frozen=True, slots=True)
class TokenAvailability:
    """Which tokens the device has, for the runs in question."""

    #: A push-to-start token is stored for the device.
    start: bool
    #: An update token is stored for the sent activity's run.
    sent_update: bool
    #: An update token is stored for the desired run.
    desired_update: bool


@dataclass(frozen=True, slots=True)
class ActivityDecision:
    """One planned push (or row forget) for one device."""

    action: ActivityAction
    run_id: str
    #: The content state to send; for ``forget`` the last known state.
    state: LiveActivityState
    #: APNs priority: 10 for start/ask/end, 5 for routine progress.
    priority: Literal[5, 10]
    #: Dismissal delay for ``end``: 15 min ended, 0 superseded/gone.
    dismissal_seconds: int | None = None
    #: Delete the ``live_activities`` row (see module docstring).
    delete_row: bool = False


def eligible(origin: RunOrigin, owner_visible: bool) -> bool:
    """True when a run may own a Live Activity at all."""
    return owner_visible and origin in ("chat", "scheduled")


def newest_candidate(candidates: Iterable[ActivityCandidate]) -> ActivityCandidate | None:
    """The newest eligible run (terminal counts), or ``None``."""
    eligible_runs = [run for run in candidates if eligible(run.origin, run.owner_visible)]
    if not eligible_runs:
        return None
    return max(eligible_runs, key=lambda run: (run.sequence, run.run_id))


def plan_activity(
    sent: SentActivity | None,
    desired: ActivityCandidate | None,
    *,
    now: int,
    tokens: TokenAvailability,
) -> tuple[ActivityDecision, ...]:
    """Plan one device's next push(es) toward ``desired``.

    ``desired`` is the newest eligible run (``newest_candidate``), or
    ``None`` when no eligible run remains — its run was pruned or
    deleted. At most two decisions come back: ending a superseded
    activity, then starting its replacement.
    """
    if desired is None:
        return _clear(sent, tokens.sent_update)
    if desired.state.is_terminal:
        if sent is not None and sent.run_id == desired.run_id:
            if sent.ended or not tokens.desired_update:
                # Already ended, or never reached the phone (no update
                # token ever uploaded): nothing to end, drop the row.
                return (_forget(desired.run_id, desired.state),)
            return (_end(desired.run_id, desired.state, END_DISMISSAL_SECONDS),)
        # A newer run started and ended before this device reconciled:
        # clear whatever older activity it holds, start nothing.
        return _clear(sent, tokens.sent_update)
    decisions: list[ActivityDecision] = []
    if sent is not None and sent.run_id != desired.run_id:
        decisions.extend(_clear(sent, tokens.sent_update))
        sent = None
    if sent is not None and sent.ended:
        # Same run, already ended, yet desired non-terminal: terminal
        # is irreversible, so this is stale bookkeeping — forget it
        # and never resurrect the activity.
        return (_forget(sent.run_id, sent.state),)
    if sent is None:
        if tokens.start:
            decisions.append(ActivityDecision("start", desired.run_id, desired.state, priority=10))
        return tuple(decisions)
    update = _update(sent, desired, now=now, can_update=tokens.desired_update)
    if update is not None:
        decisions.append(update)
    return tuple(decisions)


def _clear(sent: SentActivity | None, can_update: bool) -> tuple[ActivityDecision, ...]:
    """End a held activity silently and at once, or just forget its row."""
    if sent is None:
        return ()
    if sent.ended or not can_update:
        return (_forget(sent.run_id, sent.state),)
    # The run is superseded or gone, not finished: end with a stopped
    # state and no linger, so it leaves the lock screen immediately.
    stopped = replace(sent.state, phase="stopped", ask_kind=None)
    return (_end(sent.run_id, stopped, dismissal_seconds=0),)


def _update(
    sent: SentActivity, desired: ActivityCandidate, *, now: int, can_update: bool
) -> ActivityDecision | None:
    """The update for the run already on the device, if one is due."""
    if not can_update:
        # The start reached the phone but its update token has not
        # uploaded yet; the token route reconciles when it lands.
        # Never re-start: that would put a second activity up.
        return None
    # Step counts only grow; a lower re-derivation must not send the
    # island backwards.
    state = replace(desired.state, step_count=max(desired.state.step_count, sent.state.step_count))
    if state == sent.state:
        if now - sent.sent_at >= REFRESH_AFTER_SECONDS:
            priority: Literal[5, 10] = 10 if state.phase == "asking" else 5
            return ActivityDecision("update", desired.run_id, state, priority=priority)
        return None
    if (state.phase, state.ask_kind) != (sent.state.phase, sent.state.ask_kind):
        # Asking, leaving asking, or a new ask kind: the owner-visible
        # transitions go at once at priority 10. Starting to working is
        # routine progress, immediate but priority 5.
        asking_edge = "asking" in (state.phase, sent.state.phase)
        return ActivityDecision("update", desired.run_id, state, priority=10 if asking_edge else 5)
    if now - sent.sent_at < PROGRESS_MIN_INTERVAL_SECONDS:
        return None
    return ActivityDecision("update", desired.run_id, state, priority=5)


def _end(run_id: str, state: LiveActivityState, dismissal_seconds: int) -> ActivityDecision:
    return ActivityDecision(
        "end", run_id, state, priority=10, dismissal_seconds=dismissal_seconds, delete_row=True
    )


def _forget(run_id: str, state: LiveActivityState) -> ActivityDecision:
    return ActivityDecision("forget", run_id, state, priority=5, delete_row=True)
