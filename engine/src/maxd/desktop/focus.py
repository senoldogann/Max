"""Which desktop steps need an app in front, and who gets focus back (task 138).

Pure decisions, so the owner's focus rule is unit-tested without a Mac.
Clicking, typing, pressing and scrolling use accessibility actions and
pid-targeted events, which reach background windows: no app comes forward
for them. An explicit ``focus`` step activates an app, and so does input
while Max itself is in front (task 208); either way the app the owner had
in front is put back in front after the batch.

Activation is asynchronous on macOS and the system may decline it, so a
focus step only counts once the target is really the front app.
"""

from collections.abc import Sequence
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
    if owner_front is None or owner_front.casefold() == target.casefold():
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
    if restore_to is None or activated is None:
        return False
    if front is None:
        return False
    # Bundle IDs compare case-folded everywhere (task 323).
    return front.casefold() == activated.casefold() and front.casefold() != restore_to.casefold()


def _is_max(bundle: str | None, max_bundles: Sequence[str]) -> bool:
    return bundle is not None and bundle.casefold() in {b.casefold() for b in max_bundles}


def max_pids(apps: Sequence[tuple[str | None, int]], max_bundles: Sequence[str]) -> frozenset[int]:
    """Process ids of the apps whose bundle id is one of Max's."""
    return frozenset(pid for bundle, pid in apps if _is_max(bundle, max_bundles))


def targets_max(
    bundle: str | None, pid: int, max_bundles: Sequence[str], own_pids: frozenset[int]
) -> bool:
    """Whether input would reach Max itself, by bundle id or by process id."""
    return _is_max(bundle, max_bundles) or pid in own_pids


def bring_forward_needed(front: str | None, target: str, max_bundles: Sequence[str]) -> bool:
    """Whether the target must come forward before input (task 208).

    Only while Max itself is in front: the owner is typing to Max, so its
    window may cover the target's controls. Any other front app stays put,
    because pid-targeted input reaches a background app (task 138).
    """
    return (front is None or front.casefold() != target.casefold()) and _is_max(front, max_bundles)


def choose_input_path(
    cua_available: bool, owner_away: bool, cua_reason: str | None = None
) -> tuple[str, str]:
    """Which path an event step takes, and why (task 609).

    cua-driver in the background whenever it is available, whatever the
    owner's presence: it takes neither pointer nor focus. Without it,
    the owner's real pointer and keyboard only while the owner is away;
    otherwise pid-targeted events, as before. The reason carries why
    cua-driver is not used, so the batch result can say so.
    """
    if cua_available:
        return "cua", "background, owner keeps pointer and focus"
    why = f"no cua-driver: {cua_reason}" if cua_reason else "no cua-driver"
    if owner_away:
        return "real", f"owner away, {why}"
    return "pid", f"owner present, {why}"
