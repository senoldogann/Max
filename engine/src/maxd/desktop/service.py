"""A single desktop worker and native refs tied to the last issued view
and to the run that view was issued to (task 353)."""

import asyncio
import contextlib
import re
from collections.abc import AsyncGenerator, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from secrets import token_hex
from typing import Protocol

from maxd.action_identity import DESKTOP_TARGET_CHANGED, ActionIdentity, matches_identity
from maxd.approvals.types import ApprovalTitleArgs
from maxd.desktop.input import Step
from maxd.desktop.pointer import PointerOverlay
from maxd.desktop.view import (
    AxNode,
    DesktopView,
    Presentation,
    RefTable,
    ViewLimits,
    ViewNode,
    build_view,
    expand_presentation,
    present,
    search_presentation,
)
from maxd.desktop.window_root import focused_window_key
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


#: Max's own bundle ids, named once: desktop_act against either is
#: hard-denied at the gate and again, by bundle id and pid, right before
#: native input, whatever the policy or an approval says
#: (docs/permissions.md). Max merely being in front is not refused: the
#: target comes forward for the input (task 208). The agent id is
#: MaxAgent's, the launcher that starts maxd (apps/agent/).
MAX_BUNDLE_IDS: tuple[str, str] = ("dev.senoldogan.max", "dev.senoldogan.max.agent")
#: Only for a target that is Max itself, so "do not retry" stays true.
SELF_CONTROL_DENIED = "Max cannot control itself. Do not retry this or an equivalent action."
#: The most text one look returns, fence and its note included.
LOOK_MAX_CHARS: int = 8500
#: How old the snapshot behind a skeleton may be when a region of it is
#: expanded. The expansion reads the snapshot already held, so past this the
#: region it shows may no longer be what is on screen.
EXPAND_MAX_AGE_SECONDS: float = 30.0
#: Said when the held snapshot is too old to expand from.
EXPAND_STALE = "Look at the app again before expanding a region of it."
#: The note a truncated view carries inside the fence.
_BOUNDED_NOTE: str = "\n(View limited; more elements may exist.)"
#: Steps that name an app instead of a ref, and bring it to the front. Each
#: runs on its own, never in a batch.
APP_STEPS = frozenset({"focus", "open"})
#: Steps that act on the looked-at app as a whole, with no ref: a menu
#: path or a key combination. They need a look first, like a ref step.
WHOLE_APP_STEPS = frozenset({"menu", "key_combo"})


@dataclass(frozen=True, slots=True)
class Snapshot:
    app: str
    pid: int
    root: AxNode
    truncated: bool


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


@dataclass(frozen=True, slots=True)
class _LookBase:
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
    act: Callable[[], None]


def whole_app_identity(app: str, step: Step) -> ActionIdentity:
    """What a menu or key_combo step is approved as: its app and item or keys."""
    if step.action == "menu" and step.path is not None:
        return ActionIdentity(app, "AXMenuItem", " > ".join(step.path), ())
    return ActionIdentity(app, None, step.key, ())


class Driver(Protocol):
    def identify(self, app: str | None) -> str: ...
    def window_key(self, app: str | None) -> int | None: ...
    def resolve_open(self, app: str) -> ResolvedApp: ...
    def read(self, app: str | None) -> Snapshot: ...
    def prepare(
        self, snapshot: Snapshot, key: int, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...
    def prepare_app(
        self, snapshot: Snapshot, step: Step, live: Callable[[], bool]
    ) -> PreparedControl: ...
    def focus(self, app: str) -> str: ...
    def open(self, app: str, live: Callable[[], bool]) -> str: ...
    def restore_focus(self) -> str | None: ...


class DesktopService:
    def __init__(
        self, driver: Driver, clock: Callable[[], float], pointer: PointerOverlay | None = None
    ) -> None:
        self._driver = driver
        #: Max's own coloured pointer while acting (task 607); ``None``
        #: where there is no desktop to draw on (tests, non-Mac).
        self.pointer = pointer
        self._clock = clock
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="desktop")
        self.actions = asyncio.Lock()
        self._snapshot: Snapshot | None = None
        self._view: DesktopView | None = None
        self._refs = RefTable()
        # Each issued ref with the run it was issued to: the service is
        # shared by all runs, so a ref only ever acts for its own run.
        # None is the bench scripts, which look without a run.
        self._issued: dict[str, str | None] = {}
        self._withdrawn: set[str] = set()
        self._recover_withdrawn = False
        self._expandable: set[str] = set()
        # Region refs the model has been shown in a skeleton of the current
        # window. Kept apart from ``_expandable``: an act clears expandable
        # (the held snapshot is stale) but not this, so the next look's diff
        # can make the regions still present expandable again.
        self._regions_shown: set[str] = set()
        self._base: _LookBase | None = None
        self._epoch = 0

    @property
    def epoch(self) -> int:
        return self._epoch

    async def close(self) -> None:
        if self.pointer is not None:
            await self.pointer.aclose()
        async with self.actions:
            await asyncio.to_thread(self._worker.shutdown)

    @contextlib.asynccontextmanager
    async def pointer_hidden(self) -> AsyncGenerator[None]:
        """The agent pointer off screen for a screenshot the model is
        shown (task 607): a model capture wraps itself in this, so the
        arrow is never in the picture, whatever bundle exclusion the
        capture also applies. The owner's live view does not."""
        if self.pointer is None:
            yield
        else:
            async with self.pointer.hidden():
                yield

    async def _call[T](self, call: Callable[[], T]) -> T:
        return await asyncio.get_running_loop().run_in_executor(self._worker, call)

    def invalidate(self) -> None:
        self._epoch += 1
        self._snapshot = None
        self._view = None
        self._issued.clear()
        self._withdrawn.clear()
        self._recover_withdrawn = False
        self._expandable.clear()
        self._regions_shown.clear()
        self._base = None

    async def identify(self, app: str | None) -> str:
        return await self._call(lambda: self._driver.identify(app))

    async def resolve_open(self, app: str) -> ResolvedApp:
        """The app an open step's selector resolves to, launching nothing.

        The permission gate runs on this resolved ID, never on the raw
        selector Launch Services would resolve case-insensitively or by
        name (task 323); the name rides along for the approval card.
        """
        return await self._call(lambda: self._driver.resolve_open(app))

    def _fenced(self, app: str, presentation: Presentation, truncated: bool) -> str:
        """The presentation as the model reads it: Max's marker line outside
        and above the untrusted fence, only screen-derived lines inside it.
        The whole string stays within :data:`LOOK_MAX_CHARS`: ``look`` and
        ``expand`` budget the presentation for the room this takes."""
        bounded: str = _BOUNDED_NOTE if truncated else ""
        body: str = presentation.text
        if presentation.marker:
            body = body.removeprefix(presentation.marker).removeprefix("\n")
        content = re.sub(r"</(?=untrusted-desktop)", r"<\\/", body, flags=re.IGNORECASE)
        nonce = token_hex(8)
        marker: str = f"{presentation.marker}\n" if presentation.marker else ""
        return (
            f"App: {app}\n{marker}"
            f'<untrusted-desktop nonce="{nonce}">\n'
            f'{content}{bounded}\n</untrusted-desktop nonce="{nonce}">'
        )

    def _presentation_budget(self, app: str) -> int:
        """Characters a presentation of ``app`` may carry so the fenced
        result, bounded note included, stays within the look cap."""
        nonce: str = "0" * 16
        frame: str = (
            f"App: {app}\n\n"
            f'<untrusted-desktop nonce="{nonce}">\n'
            f'{_BOUNDED_NOTE}\n</untrusted-desktop nonce="{nonce}">'
        )
        return LOOK_MAX_CHARS - len(frame)

    async def look(self, app: str | None, run_id: str | None) -> str:
        """Read an app and present it: a skeleton when the window is dense, a
        diff on a repeat look at the same window within ``run_id``, else the
        full view. Without a ``run_id`` every look is a first look, so bench
        scripts that search the view never get a diff."""
        previous, previous_issued = self._base, frozenset(self._issued)
        previous_regions = frozenset(self._regions_shown)
        withdrawn, recover = frozenset(self._withdrawn), self._recover_withdrawn
        self.invalidate()
        snapshot = await self._call(lambda: self._driver.read(app))
        limits = ViewLimits(max_chars=self._presentation_budget(snapshot.app))
        view, refs = build_view(snapshot.root, limits, self._refs)
        # Keep the counter forever, but keep only keys visible in this snapshot.
        self._refs = RefTable({n.key: n.ref for n in view.nodes}, refs.next_ref)
        view = replace(view, truncated=view.truncated or snapshot.truncated)
        same_window = (
            previous is not None
            and run_id is not None
            and previous.run_id == run_id
            and previous.app == snapshot.app
            and previous.pid == snapshot.pid
            and previous.root_key == focused_window_key(snapshot.root)
        )
        diff_base = previous if same_window and not recover else None
        presentation = present(
            view,
            diff_base.view if diff_base is not None else None,
            diff_base.skeleton_presented if diff_base is not None else False,
            previous_issued if same_window else frozenset(),
            previous_regions if same_window else frozenset(),
        )
        if same_window:
            withdrawn |= presentation.withdrawn
            if presentation.kind == "diff" and not presentation.has_changes and withdrawn:
                presentation = present(view, None, False, frozenset(), frozenset())
            still_present = {f"a{node.ref}" for node in view.nodes}
            self._withdrawn = (set(withdrawn) & still_present) - presentation.issued
        self._snapshot, self._view = snapshot, view
        self._issued = dict.fromkeys(presentation.issued, run_id)
        self._expandable = set(presentation.expandable)
        self._regions_shown = (
            set(previous_regions | presentation.expandable)
            if same_window
            else set(presentation.expandable)
        )
        self._base = _LookBase(
            run_id,
            snapshot.app,
            snapshot.pid,
            focused_window_key(snapshot.root),
            view,
            presentation.skeleton_presented,
            self._clock(),
        )
        return self._fenced(snapshot.app, presentation, view.truncated)

    async def search(
        self, app: str, run_id: str | None, query: str, redact: Callable[[str], str]
    ) -> str:
        """Read an app and search the full captured view for ``query``
        (task 354): the same capture path as :meth:`look`, so the refs
        shown are current and actable for ``run_id``, and elements a
        skeleton left out are found. Only the shown hits are issued. A
        search is not a look: it leaves no diff base and nothing
        expandable, so the next look presents the window whole instead
        of diffing against a view the model never saw. ``redact`` is the
        run's secret redaction, applied before matching so the hit count is
        no oracle on a filled value."""
        self.invalidate()
        snapshot = await self._call(lambda: self._driver.read(app))
        limits = ViewLimits(max_chars=self._presentation_budget(snapshot.app))
        view, refs = build_view(snapshot.root, limits, self._refs)
        self._refs = RefTable({n.key: n.ref for n in view.nodes}, refs.next_ref)
        view = replace(view, truncated=view.truncated or snapshot.truncated)
        presentation = search_presentation(view, query, redact)
        self._snapshot, self._view = snapshot, view
        self._issued = dict.fromkeys(presentation.issued, run_id)
        return self._fenced(snapshot.app, presentation, view.truncated)

    async def expand(self, app: str | None, run_id: str | None, ref: str) -> str:
        """Read inside region ``ref`` of the skeleton the same run was last
        shown, from the snapshot already held: no new accessibility walk. The
        caller has already gated ``app`` as the app that skeleton came from,
        but the same app may have another window in front by now, so the
        current window's key must still be the snapshot's root key."""
        base, snapshot, view = self._base, self._snapshot, self._view
        if (
            base is None
            or snapshot is None
            or view is None
            or run_id is None
            or base.run_id != run_id
            or snapshot.app != app
            or self._clock() - base.taken_at > EXPAND_MAX_AGE_SECONDS
        ):
            raise DesktopError(EXPAND_STALE)
        if await self._call(lambda: self._driver.window_key(app)) != base.root_key:
            raise DesktopError(EXPAND_STALE)
        presentation = expand_presentation(
            view, ref, frozenset(self._issued), frozenset(self._expandable)
        )
        if presentation is None:
            raise DesktopError("Expand a region reference from the latest skeleton view.")
        self._issued = dict.fromkeys(presentation.issued, run_id)
        self._expandable = set(presentation.expandable)
        self._regions_shown |= presentation.expandable
        self._withdrawn.difference_update(presentation.issued)
        return self._fenced(snapshot.app, presentation, view.truncated)

    def resolve(self, step: Step, run_id: str | None) -> Target:
        if step.action in APP_STEPS and step.app is not None:
            return Target(step.app, step.action, None, None, self._epoch, None)
        snapshot, view = self._snapshot, self._view
        if snapshot is None or view is None:
            raise DesktopError("Look at the app before using a desktop reference.")
        if step.action in WHOLE_APP_STEPS:
            name = step.path[-1] if step.path is not None else None
            return Target(snapshot.app, step.action, None, snapshot, self._epoch, name)
        # A ref issued to another run is refused exactly like a stale one:
        # the caller was never shown that view (task 353).
        if step.ref not in self._issued or self._issued[step.ref] != run_id:
            if step.ref in self._withdrawn:
                self._recover_withdrawn = True
            raise DesktopError("Look again and use a reference from the latest desktop view.")
        for node in view.nodes:
            if f"a{node.ref}" == step.ref:
                if node.secure() or not node.enabled:
                    raise DesktopError("This desktop control cannot be operated.")
                return Target(snapshot.app, step.action, node, snapshot, self._epoch, None)
        raise DesktopError("Look again and use a reference from the latest desktop view.")

    async def restore_focus(self) -> str | None:
        """Put the owner's app back in front after a focus step; its bundle or None."""
        return await self._call(self._driver.restore_focus)

    async def apply(self, target: Target, step: Step) -> str | None:
        return await self.apply_checked(target, step, None)

    async def apply_checked(
        self, target: Target, step: Step, live: Callable[[], bool] | None
    ) -> str | None:
        """Run one approved step; a focus or open step returns the bundle it brought forward."""

        def still_live() -> bool:
            return live is None or live()

        def require_live() -> None:
            # Only called inside ``bring_in``/``perform`` below, which
            # run on the desktop worker thread: ``live`` re-reads the
            # gate's database and must stay off the event loop.
            if not still_live():
                raise DesktopError(ACTION_STOPPED)

        if target.epoch != self._epoch:
            raise DesktopError(DESKTOP_TARGET_CHANGED)
        if target.snapshot is not None and target.node is None:
            await self._apply_whole_app(target.snapshot, target.app, step, still_live)
            return None
        if target.snapshot is None or target.node is None:
            self.invalidate()

            def bring_in() -> str:
                require_live()
                if step.action == "open":
                    return self._driver.open(target.app, still_live)
                return self._driver.focus(target.app)

            return await self._call(bring_in)
        snapshot, node = target.snapshot, target.node
        approved = ActionIdentity(target.app, node.role, node.label, ())

        def perform() -> None:
            current = self._driver.prepare(snapshot, node.key, step, still_live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            require_live()
            current.act()

        try:
            await self._call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
        # The act changed the app, so the held snapshot no longer shows what
        # an expansion would read: regions stop being expandable until a
        # fresh look. ``_regions_shown`` is kept, so that look's diff can
        # make the regions still present expandable again from its fresh
        # snapshot. The batch's remaining steps were resolved before the
        # first one ran, so they are unaffected.
        self._expandable.clear()
        return None

    async def _apply_whole_app(
        self, snapshot: Snapshot, app: str, step: Step, live: Callable[[], bool]
    ) -> None:
        """Run an approved menu or key_combo step on the looked-at app."""
        approved = whole_app_identity(app, step)

        def perform() -> None:
            current = self._driver.prepare_app(snapshot, step, live)
            if not matches_identity(approved, current.identity):
                raise DesktopError(DESKTOP_TARGET_CHANGED)
            if not live():
                raise DesktopError(ACTION_STOPPED)
            current.act()

        try:
            await self._call(perform)
        except (Exception, asyncio.CancelledError):
            self.invalidate()
            raise
