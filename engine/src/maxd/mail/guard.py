"""The reply sweep's guard over the engine's real stores (review-522-r1).

The sweep is not a run, so neither the gate nor Stop everything reaches
it by themselves: this reads the permission policy, the scheduler hold
and the launcher before each sweep. Every read that fails counts as a
reason to skip, as the scheduler's hold read does.
"""

import logging
from collections.abc import Callable
from pathlib import Path

from maxd.mail.replies import SweepGuard
from maxd.store.goals import ScheduleStore
from maxd.store.policy import Policy, PolicyStore, effective_result

logger = logging.getLogger(__name__)


def policy_blocks_mail(policy: Policy | None) -> bool:
    """Whether Mac control is Blocked (or invalid) in any approval mode.

    ``None`` is an unreadable policy, which blocks like it does in the gate.
    """
    if policy is None:
        return True
    choice = policy.choice_for("desktop_control")
    return any(
        effective_result("desktop_control", choice, mode) == "block"
        for mode in ("full_auto", "ask_risky")
    )


def _read_policy(store: PolicyStore) -> Policy | None:
    try:
        return store.read()
    except Exception as error:
        logger.warning("mail_sweep_policy_unreadable", extra={"error": type(error).__name__})
        return None


def _held(store: ScheduleStore) -> bool:
    try:
        return store.scheduler_hold().paused
    except Exception as error:
        logger.warning("mail_sweep_hold_unreadable", extra={"error": type(error).__name__})
        return True


def sweep_guard(
    database_path: Path, stopping: Callable[[], bool], stops: Callable[[], int]
) -> SweepGuard:
    """The guard over the engine database and the run launcher.

    ``stopping`` says whether a Stop everything, shutdown or erase pauses
    runs; ``stops`` counts the Stop everything requests started so far.
    """
    policy = PolicyStore(database_path)
    schedules = ScheduleStore(database_path)
    return SweepGuard(
        blocked=lambda: policy_blocks_mail(_read_policy(policy)),
        held=lambda: _held(schedules),
        stopping=stopping,
        stops=stops,
    )
