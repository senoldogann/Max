"""Which desktop steps need an app in front, and who gets focus back (task 138).

Pure decisions, so the owner's focus rule is unit-tested without a Mac.
Clicking, typing, pressing and scrolling use accessibility actions and
pid-targeted events, which reach background windows: no app comes forward
for them. Only an explicit ``focus`` step activates an app, and then the
app the owner had in front is put back in front after the batch.

Activation is asynchronous on macOS and the system may decline it, so a
focus step only counts once the target is really the front app.
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FocusPlan:
    """What one step does to the front app."""

    activate: bool
    #: The bundle whose app gets focus back afterwards, or ``None``.
    restore_to: str | None
    note: str | None


def plan_focus(action: str, target: str, owner_front: str | None) -> FocusPlan:
    """Decide activation for one step.

    Only a ``focus`` step brings ``target`` to the front. When the owner had
    another app in front, that app is restored when the batch ends. The
    owner's front app is ``None`` when it cannot be read; then the step
    still activates, but nothing is restored.
    """
    if action != "focus":
        return FocusPlan(False, None, None)
    if owner_front is None or owner_front == target:
        return FocusPlan(True, None, f"{target} is in front.")
    return FocusPlan(
        True,
        owner_front,
        f"{target} comes to the front; {owner_front} gets focus back when the batch ends.",
    )


def restore_needed(restore_to: str | None, activated: str | None, front: str | None) -> bool:
    """Whether focus still has to go back.

    Only when the app this step activated is still in front: an owner who
    moved to another app by hand keeps their own choice.
    """
    if restore_to is None:
        return False
    if front is None:
        return False
    return front == activated and front != restore_to


def wait_for_front(
    target: str,
    read_front: Callable[[], str | None],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    timeout_s: float,
    interval_s: float,
) -> bool:
    """Whether ``target`` became the front app within ``timeout_s``.

    ``read_front`` gives the bundle in front right now. It is read at least
    once and again every ``interval_s`` until the deadline, so an activation
    the system has not shown yet is never taken for one that happened.
    """
    deadline = clock() + timeout_s
    while True:
        if read_front() == target:
            return True
        if clock() >= deadline:
            return False
        sleep(interval_s)
