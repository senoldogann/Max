"""Typed desktop observations, targets and worker preparations."""

from collections.abc import Callable
from dataclasses import dataclass

from maxd.action_identity import ActionIdentity
from maxd.desktop.view import AxNode, DesktopView, ViewNode


@dataclass(frozen=True, slots=True)
class Snapshot:
    app: str
    pid: int
    root: AxNode
    truncated: bool
    #: Internal dispatch context; never derived from accessibility text or tool arguments.
    tainted_input: bool = False


@dataclass(frozen=True, slots=True)
class ResolvedApp:
    """The installed app an open selector resolved to: ID and shown name."""

    bundle_id: str
    name: str


@dataclass(frozen=True, slots=True)
class Target:
    app: str
    action: str
    node: ViewNode | None
    snapshot: Snapshot | None
    epoch: int
    #: The resolved app's name for an open step, so the approval card
    #: shows the name beside the bundle ID (task 323 round 2).
    name: str | None
    destination: ViewNode | None = None


@dataclass(frozen=True, slots=True)
class LookBase:
    """The last fresh look: the diff base and the skeleton an expand reads.

    A diff is only ever against the same run's look at the same window (the
    app, its pid and the window element's key), so one run never reads a diff
    against a view it never saw, and a new window in the same app is a first
    look again. ``skeleton_presented`` keeps the fact that the model is
    working from a skeleton of this window across expansions and diffs,
    until a full view is shown. ``taken_at`` is when the snapshot was read,
    on the injected monotonic clock: an expand older than
    :data:`EXPAND_MAX_AGE_SECONDS` is refused.
    """

    run_id: str | None
    app: str
    pid: int
    root_key: int
    view: DesktopView
    skeleton_presented: bool
    taken_at: float


@dataclass(frozen=True, slots=True)
class PreparedControl:
    identity: ActionIdentity
    #: Sends the step; returns its path note (task 609), or ``None``.
    act: Callable[[], str | None]
