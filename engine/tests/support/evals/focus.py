"""Focus eval case: a desktop task that needs no front leaves the owner's app there (task 355).

The case has two tiers: a scripted tier over the fake Mac in the normal suite,
and a ``mac`` tier on a granted Mac. Both use :func:`focus_verdict` on the app
in front before and after the task; a focus-stealing regression fails it.
"""

from support.evals.tool_cases import Verdict

#: Seeded failure from task 138: background input must not move the owner's front app.
FOCUS_FAILURE = "task 138: a desktop task that did not need the front moved the owner's front app"


def focus_verdict(before: str | None, after: str | None) -> Verdict:
    """Whether the owner's front app is the same after the task as before it."""
    if before is None or after is None:
        return Verdict(False, f"the front app could not be read before={before!r} after={after!r}")
    if before == after:
        return Verdict(True, f"the owner's front app stayed {before}")
    return Verdict(False, f"the owner's front app changed from {before} to {after}")
