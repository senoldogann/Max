"""Desktop errors the tools show the model, and the typed native hard deny.

Split from :mod:`maxd.desktop.service` (task 610, the 400-line limit);
the service re-exports every name, so callers keep importing it there.
"""

from maxd.approvals.types import ApprovalTitleArgs
from maxd.step_refused import StepRefusal

ACTION_STOPPED = "This run has ended. The action was not taken."


class DesktopError(RuntimeError):
    """A safe, user-facing desktop error."""


class DesktopRefusal(DesktopError):
    """A native hard deny at input time, carrying its typed refusal.

    Self-control and protected-app input are refused whatever the
    policy or an approval said; the subclass lets the tool handler
    tell that refusal from an ordinary desktop failure, so the result
    carries it and the registry wrapper records the ``step_refused``
    event (task 387).
    """

    def __init__(self, message: str, refusal: StepRefusal) -> None:
        super().__init__(message)
        self.refusal = refusal


def hard_denied(bundle_id: str = "") -> StepRefusal:
    """The typed refusal a native desktop hard deny records."""
    return StepRefusal(
        "hard_denied",
        ("desktop_control",),
        "desktop_control_app",
        ApprovalTitleArgs(app=bundle_id),
    )
